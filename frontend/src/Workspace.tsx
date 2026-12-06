import { Fragment, useEffect, useMemo, useRef, useState } from 'react'
import { LogOut, Plus, Radio, Search, Settings, Wallet, X } from 'lucide-react'
import { agents as avatarStyles, Avatar } from './Agents'
import { WorkspaceSettings } from './WorkspaceSettings'
import type { AccountNamespace } from './signal-types'
import { NewBot, type NewBotDetails } from './NewBot'
import { AgentConversation } from './AgentConversation'
import { AgentWalletPanel } from './AgentWalletPanel'
import { useBrowserNotifications } from './BrowserNotifications'
import { WorkspaceSetupChat } from './SetupConversation'
import { accountStarters, type SetupContext } from './setup-chat'
import { createGovernedWallet, type WalletSetupApproval } from './hedera-wallet'
import { WalletSetupDialog } from './WalletSetupDialog'
import type { Address } from 'viem'
import { createWorkspaceApi, type Observation, type PolicyTerms, type WalletSetupProgress, type WorkspaceAgent } from './workspace-api'
import type { WalletAccessState } from './WalletAccess'
import { errorText, hint, iconGhost, pillOutline, railIcon, railRow } from './ui'

const shortAddress = (value: string) => `${value.slice(0, 6)}…${value.slice(-4)}`
const message = (error: unknown) => error instanceof Error ? error.message : 'The workspace could not load.'

export function Workspace({ wallet, signOut, signOutError }: {
  wallet: WalletAccessState
  signOut: () => void
  signOutError: boolean
}) {
  const token = useRef(wallet.getAccessToken)
  useEffect(() => { token.current = wallet.getAccessToken }, [wallet.getAccessToken])
  const api = useMemo(() => createWorkspaceApi(() => token.current()), [])
  useBrowserNotifications(api, wallet.address)
  const [watches, setWatches] = useState<WorkspaceAgent[] | null>(null)
  const [selected, setSelected] = useState(() => new URLSearchParams(location.search).get('agent') ?? '')
  const [account, setAccount] = useState<AccountNamespace | null>()
  const [accountError, setAccountError] = useState('')
  const [settings, setSettings] = useState(() => location.pathname.replace(/\/+$/, '') === '/app/settings')
  const [publisher, setPublisher] = useState(() => new URLSearchParams(location.search).get('publisher') ?? '')
  const [listError, setListError] = useState('')
  const [refreshList, setRefreshList] = useState(0)
  const [chatPrefill, setChatPrefill] = useState<{ agentId: string; text: string; start?: boolean }>()
  const [workspaceChat, setWorkspaceChat] = useState<'new' | 'account' | null>(null)
  const [walletSetup, setWalletSetup] = useState<Record<string, WalletSetupProgress>>({})
  const [walletApproval, setWalletApproval] = useState<{ agentName: string; approval: WalletSetupApproval }>()
  const finishWalletApproval = useRef<((accepted: boolean) => void) | undefined>(undefined)
  useEffect(() => () => finishWalletApproval.current?.(false), [])
  const walletSetupQueue = useRef(Promise.resolve())
  const queuedWallets = useRef(new Set<string>())
  const [searchOpen, setSearchOpen] = useState(false)
  const [query, setQuery] = useState('')
  const searchField = useRef<HTMLInputElement>(null)
  const searchButton = useRef<HTMLButtonElement>(null)
  const watch = watches?.find((item) => item.id === selected)
  const avatar = watch?.appearance ?? avatarStyles[Math.max(0, watches?.findIndex((item) => item.id === selected) ?? 0) % avatarStyles.length]
  const searchTerm = query.trim().toLowerCase()
  const filtered = watches?.flatMap((item, index) => !item.archived && item.name.toLowerCase().includes(searchTerm)
    ? [{ item, appearance: item.appearance ?? avatarStyles[index % avatarStyles.length] }] : [])

  useEffect(() => {
    if (searchOpen) searchField.current?.focus()
  }, [searchOpen])

  useEffect(() => {
    const controller = new AbortController()
    void api<AccountNamespace | null>('/v1/identity', { signal: controller.signal })
      .then(setAccount).catch((error: unknown) => {
        if (!controller.signal.aborted) setAccountError(message(error))
      })
    function onHistoryChange() {
      setSettings(location.pathname.replace(/\/+$/, '') === '/app/settings')
    }
    window.addEventListener('popstate', onHistoryChange)
    return () => { controller.abort(); window.removeEventListener('popstate', onHistoryChange) }
  }, [api])

  useEffect(() => {
    const controller = new AbortController()
    void api<WorkspaceAgent[]>('/v1/agents', { signal: controller.signal }).then((items) => {
      if (controller.signal.aborted) return
      setWatches(items)
      setSelected((currentId) => items.some(({ id }) => currentId === id)
        ? currentId : (items.find((item) => !item.archived)?.id ?? items[0]?.id ?? ''))
    }).catch((error: unknown) => { if (!controller.signal.aborted) setListError(message(error)) })
    return () => controller.abort()
  }, [api, refreshList])

  function showSettings(value: boolean) {
    if (value !== settings) history.pushState(null, '', value ? '/app/settings' : '/app')
    setSettings(value)
    if (value) setChatPrefill(undefined)
    else if (watch?.archived) setSelected(watches?.find((item) => !item.archived)?.id ?? '')
  }

  function dismissPublisher() {
    setPublisher('')
    if (new URLSearchParams(location.search).has('publisher')) history.replaceState(null, '', '/app')
  }

  function choose(id: string) {
    showSettings(false)
    setWorkspaceChat(null)
    setChatPrefill(undefined)
    setSelected(id)
  }

  function closeSearch() {
    setQuery('')
    setSearchOpen(false)
    searchButton.current?.focus()
  }

  function confirmWalletSetup(agentId: string, approval: WalletSetupApproval, fallbackName = 'Agent') {
    if (finishWalletApproval.current) return Promise.resolve(false)
    const agentName = watches?.find(({ id }) => id === agentId)?.name ?? fallbackName
    return new Promise<boolean>((resolve) => {
      finishWalletApproval.current = resolve
      setWalletApproval({ agentName, approval })
    })
  }

  function decideWalletSetup(accepted: boolean) {
    const resolve = finishWalletApproval.current
    finishWalletApproval.current = undefined
    setWalletApproval(undefined)
    resolve?.(accepted)
  }

  function provisionWallets(ids: string[], names?: ReadonlyMap<string, string>) {
    const queued = ids.filter((id) => !queuedWallets.current.has(id))
    if (!queued.length) return walletSetupQueue.current
    for (const id of queued) queuedWallets.current.add(id)
    const owner = wallet.address as Address | undefined
    walletSetupQueue.current = walletSetupQueue.current.then(async () => {
      try {
        for (const id of queued) {
          const update = (status: WalletSetupProgress['status'], text: string) =>
            setWalletSetup((current) => ({ ...current, [id]: { status, text } }))
          update('working', 'Preparing my governed wallet on Hedera Testnet…')
          try {
            if (!owner) throw new Error('Connect your owner wallet to finish governed wallet setup.')
            const address = await createGovernedWallet(api, wallet, id, owner, (text) => update('working', text),
              (approval) => confirmWalletSetup(id, approval, names?.get(id)))
            update('ready', `My governed wallet is ready on Hedera Testnet. Its funding address is ${address}.`)
          } catch (error) {
            update('pending', message(error))
            break
          }
        }
      } finally {
        for (const id of queued) queuedWallets.current.delete(id)
      }
    })
    return walletSetupQueue.current
  }

  async function createAgent(name: string, setup?: Omit<NewBotDetails, 'name'>) {
    const created = await api<WorkspaceAgent>('/v1/agents', {
      method: 'POST',
      headers: setup ? { 'Idempotency-Key': setup.requestKey } : undefined,
      body: JSON.stringify({ name, appearance: setup?.appearance }),
    })
    setWatches((items) => [...(items ?? []).filter(({ id }) => id !== created.id), created])
    choose(created.id)
    void provisionWallets([created.id], new Map([[created.id, created.name]]))
  }

  async function createMarketTeam() {
    const team = await api<{ lead_id: string; agent_ids?: string[] }>('/v1/market-team', { method: 'POST' })
    const agents = await api<WorkspaceAgent[]>('/v1/agents')
    setWatches(agents)
    choose(team.lead_id)
    void provisionWallets([team.lead_id, ...(team.agent_ids ?? []).filter((id) => id !== team.lead_id)],
      new Map(agents.map(({ id, name }) => [id, name])))
  }

  async function queueObservation(data: Observation, key: string) {
    await api(`/v1/agents/${selected}/runs`, {
      method: 'POST', body: JSON.stringify(data), headers: { 'Idempotency-Key': key },
    })
  }

  async function savePolicy(data: PolicyTerms) {
    await api(`/v1/agents/${selected}/policy-drafts`, { method: 'POST', body: JSON.stringify(data) })
  }

  function startWorkspaceChat(kind: 'new' | 'account') {
    showSettings(false)
    setWorkspaceChat(kind)
  }

  function prefillChat(text: string, start = false) {
    setChatPrefill({ agentId: selected, text, start })
    setWorkspaceChat(null)
    showSettings(false)
  }

  const setupContext: SetupContext = {
    api, wallet, account, agent: watch,
    confirmWalletSetup,
    walletProvisioning: watch ? walletSetup[watch.id]?.status === 'working' : false,
    onAccount: (identity) => { setAccount(identity); setAccountError('') },
    onCreate: createAgent,
    onPolicy: savePolicy,
    onObservation: queueObservation,
    onRename: async (name) => {
      const changed = await api<WorkspaceAgent>(`/v1/agents/${selected}/name`, { method: 'POST', body: JSON.stringify({ name }) })
      setWatches((items) => items?.map((item) => item.id === changed.id ? { ...item, ...changed } : item) ?? null)
    },
  }
  const firstBot = watches?.every((item) => item.archived)
  const activeWorkspaceChat = workspaceChat ?? (firstBot ? 'new' : null)

  return (
    <div className="grid h-dvh min-w-0 grid-rows-[minmax(0,1fr)] has-[>p]:grid-rows-[auto_minmax(0,1fr)]">
      {walletApproval && <WalletSetupDialog {...walletApproval} onDecision={decideWalletSetup} />}
      {signOutError && <p className={`${errorText} px-[18px]`} role="alert">Sign-out failed. Try again.</p>}
      <div className="grid min-h-0 grid-cols-[260px_minmax(0,1fr)] max-md:grid-cols-[minmax(0,1fr)] max-md:grid-rows-[auto_minmax(0,1fr)]">
        <aside className="grid min-w-0 grid-cols-[minmax(0,1fr)] grid-rows-[auto_minmax(0,1fr)_auto] border-r border-line bg-sidebar px-2 py-2.5 max-md:grid-cols-[minmax(0,1fr)_auto] max-md:grid-rows-[auto_auto] max-md:gap-x-1.5 max-md:border-r-0 max-md:border-b max-md:px-3 max-md:py-[7px]" aria-label="Workspace" data-empty={firstBot}>
          <header className="flex min-h-12 items-center justify-between gap-2.5 px-1.5 pb-2 max-md:col-span-full max-md:pb-1">
            <a className="flex items-center gap-2 text-[15px] font-semibold" href="/"><span className="brand-eyes" aria-hidden="true"><span /><span /></span>Lookout</a>
            {!firstBot && <div className="flex items-center gap-1">
              <button ref={searchButton} className={iconGhost} type="button" aria-label="Search agents" title="Search agents"
                aria-expanded={searchOpen} disabled={!watches?.length} onClick={() => searchOpen ? closeSearch() : setSearchOpen(true)}>
                <Search size={16} aria-hidden />
              </button>
              <button className={iconGhost} type="button" aria-label="Create an agent" title="Create an agent" disabled={watches === null}
                onClick={() => startWorkspaceChat('new')}><Plus size={18} aria-hidden /></button>
            </div>}
          </header>
          <div className="flex min-h-0 min-w-0 flex-col">
            {searchOpen && <form className="mx-0.5 mb-1.5 flex items-center gap-1 rounded-sm border border-line pl-2 focus-within:bg-panel" role="search" onSubmit={(event) => {
              event.preventDefault()
              if (filtered?.length) {
                choose(filtered[0].item.id)
                closeSearch()
              }
            }}>
              <label className="sr-only" htmlFor="agent-search">Search agents by name</label>
              <input ref={searchField} className="min-h-10 min-w-0 flex-1 bg-transparent text-[13px] [&::-webkit-search-cancel-button]:hidden" id="agent-search" type="search" value={query} placeholder="Search agents"
                onChange={(event) => setQuery(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Escape') closeSearch()
                  if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
                    event.preventDefault()
                    event.currentTarget.form?.requestSubmit()
                  }
                }} />
              <button className={iconGhost} type="button" aria-label="Close agent search" onClick={closeSearch}><X size={15} aria-hidden /></button>
            </form>}
            <nav className="grid grid-cols-[minmax(0,1fr)] content-start gap-px overflow-auto max-md:flex max-md:min-w-0 max-md:p-[3px]" aria-label="Agents">
              {watches === null && !listError && <p className={hint} role="status">Loading agents…</p>}
              {listError && <div className="grid justify-items-start gap-2 px-2 py-1 text-[13px]"><p role="alert">{listError}</p><button className={pillOutline} onClick={() => { setListError(''); setRefreshList((count) => count + 1) }}>Retry</button></div>}
              {firstBot && <button className={railRow} type="button" aria-pressed={!settings && activeWorkspaceChat === 'new'} onClick={() => startWorkspaceChat('new')}>
                <Avatar agent={{ shape: 'watch' }} className="w-[22px]" /><strong className="block truncate text-[13px] font-medium">Create your first bot</strong>
              </button>}
              {filtered?.length === 0 && searchTerm && <p className={`${hint} px-2 py-1`} role="status">No agents found</p>}
              {filtered?.map(({ item, appearance }) => (
                <button key={item.id} className={railRow} type="button" aria-pressed={!settings && !activeWorkspaceChat && item.id === selected} onClick={() => {
                  choose(item.id)
                  if (searchOpen) closeSearch()
                }}>
                  <Avatar agent={appearance} className="w-[22px]" />
                  <span className="min-w-0"><strong className="block truncate text-[13px] font-medium">{item.name}</strong>{item.threshold_bps !== null && <small className="block truncate text-xs text-muted max-md:hidden">HBAR lending watch</small>}</span>
                </button>
              ))}
            </nav>
          </div>
          <div className="flex items-center justify-end gap-[3px] pt-1.5 max-md:self-center max-md:pt-0">
            <button className="mr-auto flex min-h-9 min-w-0 items-center gap-[7px] rounded-sm px-[7px] text-xs text-muted transition-colors hover:bg-raised hover:text-fg" type="button" onClick={() => startWorkspaceChat('account')} title={account?.name ?? wallet.address ?? 'Account'}>
              <Wallet size={16} aria-hidden className="shrink-0" /><span className="truncate max-md:sr-only">{account?.name ?? (wallet.address ? shortAddress(wallet.address) : 'Account')}</span>
            </button>
            <button className={railIcon} type="button" aria-label="Sign out" title="Sign out" onClick={signOut}>
              <LogOut size={17} aria-hidden />
            </button>
            <button className={railIcon} type="button" aria-label="Settings" title="Settings"
              aria-pressed={settings} onClick={() => showSettings(true)}>
              <Settings size={19} aria-hidden="true" />
            </button>
          </div>
        </aside>

        <main className="min-w-0 overflow-auto bg-panel has-[>.workspace-conversation]:grid has-[>.workspace-conversation]:grid-rows-[auto_minmax(0,1fr)] has-[>.workspace-conversation]:overflow-hidden">
          {settings ? <WorkspaceSettings api={api} agents={watches} selected={selected} wallet={wallet} account={account} accountError={accountError}
            walletSetup={walletSetup} onWalletSetup={provisionWallets}
            onSelect={(id) => { setSelected(id); setChatPrefill(undefined) }} onBack={() => showSettings(false)}
            onAgentUpdate={(changed) => setWatches((items) => items?.map((item) => item.id === changed.id ? changed : item) ?? null)}
            onAgentDelete={(id) => {
              const remaining = watches?.filter((item) => item.id !== id) ?? []
              setWatches(remaining)
              setSelected(remaining.find((item) => !item.archived)?.id ?? remaining[0]?.id ?? '')
            }}
            onChat={prefillChat} onAccount={() => startWorkspaceChat('account')} />
            : activeWorkspaceChat === 'new' ? <NewBot create={({ name, ...setup }) => createAgent(name, setup)}
              createMarketTeam={createMarketTeam}
              back={watches?.length ? () => setWorkspaceChat(null) : undefined} />
            : activeWorkspaceChat === 'account' ? <WorkspaceSetupChat avatar={avatar}
              context={{ ...setupContext, agent: undefined }} title="Lookout account"
              initialPrompt={account
                ? `I’m Lookout. Your account is ${account.name}. I can help you link a different ENS name, or you can ask an agent in its own chat to publish a name beneath your account so others can find it.`
                : 'I’m Lookout. I can help you claim an ENS name for your account or link one you already own. Then you can ask any agent in its own chat to publish a name beneath it so others can find it. Would you like to claim a name or link one?'}
              loadError={accountError}
              prompts={accountStarters} close={() => setWorkspaceChat(null)} /> : !watch ? (
            <div className="mx-auto my-[clamp(28px,9vh,100px)] grid max-w-[550px] justify-items-start gap-3 p-6">
              <span className="grid size-[46px] shrink-0 place-items-center rounded-md bg-raised text-mint"><Radio size={26} aria-hidden="true" /></span>
              <h1 className="text-[clamp(26px,4vw,40px)] leading-[1.05] font-medium tracking-[-0.03em]">{listError ? 'Workspace unavailable' : watches === null ? 'Opening your workspace' : 'Create your first agent'}</h1>
              <p className="max-w-[35ch] text-[15px] text-muted">{listError ? 'Retry to load the agents in your account.' : watches === null ? 'Loading your saved agents.' : 'Give your agent a name, then tell it what to do in chat.'}</p>
            </div>
          ) : <>
            <header className="flex min-h-12 items-center gap-3 border-b border-line px-5">
              <div className="flex min-w-0 items-center gap-2"><Avatar agent={avatar} className="w-5" /><h1 className="text-[13px] font-medium [overflow-wrap:anywhere]">{watch.name}</h1></div>
            </header>
            <div className="workspace-conversation flex min-h-0 flex-1 max-[750px]:flex-col">
              <Fragment key={watch.id}>
                <AgentConversation agent={watch} avatar={avatar} api={api} wallet={wallet} linkedPublisher={publisher}
                  dismissPublisher={dismissPublisher} setupContext={setupContext}
                  walletSetup={walletSetup[watch.id]}
                  prefill={chatPrefill?.agentId === watch.id ? chatPrefill : undefined} />
                <AgentWalletPanel api={api} agentId={watch.id} settingUp={walletSetup[watch.id]?.status === 'working'}
                  refreshKey={walletSetup[watch.id]?.status} onSetup={() => void provisionWallets([watch.id])}
                  onList={() => prefillChat('List agent', true)} />
              </Fragment>
            </div>
          </>}
        </main>
      </div>
    </div>
  )
}
