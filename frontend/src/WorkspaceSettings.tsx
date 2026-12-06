import { useEffect, useId, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import type { Address } from 'viem'
import { Activity, ArrowLeft, ArrowUpRight, Bell, BookOpen, Check, ChevronDown, Clock3, MessageSquare, ShieldCheck, Wallet } from 'lucide-react'
import { agents as avatarStyles, Avatar } from './Agents'
import { SecretSettings } from './SecretSettings'
import { TelegramSettings } from './TelegramSettings'
import { BrowserNotifications } from './BrowserNotifications'
import { AgentWalletSettings, WalletSettings } from './WalletSettings'
import { GovernedWalletOwner } from './GovernedWalletOwner'
import type { WalletAccessState } from './WalletAccess'
import type { AccountNamespace, Api } from './signal-types'
import { connectorLabels, type AgentControl, type Connector, type Execution, type Run, type WalletSetupProgress, type WatchStatus, type WorkspaceAgent } from './workspace-api'
import { appPanel, emptyState, errorText, factsDl, ghostAction, hint, link, memoryCard, pillOutline, pillOutlineSm, policyDetail, policyRow, sectionHeading, settingsH2, tab, tag } from './ui'

const percent = new Intl.NumberFormat(undefined, { style: 'percent', minimumFractionDigits: 2, maximumFractionDigits: 2 })
const amount = new Intl.NumberFormat(undefined, { maximumFractionDigits: 8 })
const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })
const rate = (basisPoints: number) => percent.format(basisPoints / 10000)
const hbar = (tinybar: number) => `${amount.format(tinybar / 100000000)} HBAR`
const stamp = (iso: string) => dateTime.format(new Date(/(?:Z|[+-]\d\d:\d\d)$/.test(iso) ? iso : `${iso}Z`))
const shortAddress = (value: string) => `${value.slice(0, 6)}…${value.slice(-4)}`
const message = (error: unknown) => error instanceof Error ? error.message : 'The workspace could not load.'

const runStates = {
  queued: 'Queued',
  running: 'Evaluating',
  succeeded: 'Complete',
  failed: 'Failed',
}

function ActivityCard({ run }: { run: Run }) {
  const opportunity = run.result?.kind === 'opportunity'
  const complete = run.status === 'succeeded'
  const Icon = opportunity ? Bell : complete ? Activity : Clock3
  const title = opportunity ? 'Watch threshold reached' : complete ? 'Rate below threshold' : run.status === 'failed' ? 'Evaluation failed' : 'HBAR lending evaluation'
  let source: URL | undefined
  try { source = new URL(run.observation.source) } catch { /* An invalid link stays hidden. */ }
  return (
    <article className="grid grid-cols-[auto_minmax(0,1fr)_auto] gap-3 rounded-md border border-line bg-sidebar p-[13px] max-[750px]:grid-cols-[auto_minmax(0,1fr)] max-[750px]:[&>time]:col-start-2">
      <span className={`grid size-9 shrink-0 place-items-center rounded-sm bg-raised ${opportunity ? 'text-mint' : 'text-muted'}`}><Icon size={18} aria-hidden="true" /></span>
      <div>
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1"><h3 className="text-sm font-medium">{title}</h3><span className={`${tag} !px-[7px] !py-0.5 ${run.status === 'failed' ? '!text-[#f2a4a4]' : ''}`}>{runStates[run.status]}</span></div>
        <p className={hint}><strong className="font-mono font-normal text-fg tabular-nums">{rate(run.observation.rate_bps)}</strong> observed annual rate</p>
        {source && ['https:', 'http:'].includes(source.protocol) &&
          <a className={link} href={source.href} target="_blank" rel="noreferrer">{source.hostname} <ArrowUpRight size={13} aria-hidden="true" /></a>}
      </div>
      <time className={hint} dateTime={run.created_at}>{stamp(run.created_at)}</time>
    </article>
  )
}

type AgentPanel = 'memory' | 'activity' | 'identity' | 'policy'
type Panel = AgentPanel | 'secrets' | 'wallet' | 'notifications'
const panels: { id: Panel; name: string }[] = [
  { id: 'secrets', name: 'Secrets' },
  { id: 'wallet', name: 'Wallet' },
  { id: 'memory', name: 'Memory' },
  { id: 'activity', name: 'Activity' },
  { id: 'identity', name: 'Identity' },
  { id: 'policy', name: 'Account & policy' },
  { id: 'notifications', name: 'Notifications' },
]

type SettingsProps = {
  api: Api
  agents: WorkspaceAgent[] | null
  selected: string
  wallet: WalletAccessState
  account?: AccountNamespace | null
  accountError: string
  walletSetup: Record<string, WalletSetupProgress>
  onWalletSetup: (ids: string[]) => Promise<void>
  onSelect: (id: string) => void
  onAgentUpdate: (agent: WorkspaceAgent) => void
  onAgentDelete: (id: string) => void
  onBack: () => void
  onChat: (prompt: string) => void
  onAccount: () => void
}

function SettingsAgentPicker({ agents, selected, onSelect }: {
  agents: WorkspaceAgent[]; selected: string; onSelect: (id: string) => void
}) {
  const labelId = useId()
  const valueId = useId()
  const listId = useId()
  const picker = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  const agentIndex = agents.findIndex(({ id }) => id === selected)
  const agent = agents[agentIndex]

  useEffect(() => {
    if (!open) return
    const option = list.current?.querySelector<HTMLButtonElement>('[aria-selected="true"]')
      ?? list.current?.querySelector<HTMLButtonElement>('[role="option"]')
    option?.focus()

    function closeOutside(event: PointerEvent) {
      if (event.target instanceof Node && !picker.current?.contains(event.target)) setOpen(false)
    }
    document.addEventListener('pointerdown', closeOutside)
    return () => document.removeEventListener('pointerdown', closeOutside)
  }, [open])

  function close() {
    trigger.current?.focus()
    setOpen(false)
  }

  function navigate(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === 'Escape') {
      event.preventDefault()
      close()
      return
    }
    if (event.key === 'Tab') {
      close()
      return
    }
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
    event.preventDefault()
    const options = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="option"]'))
    const current = options.findIndex((option) => option === document.activeElement)
    const last = options.length - 1
    const next = { ArrowDown: Math.min(current + 1, last), ArrowUp: Math.max(current - 1, 0), Home: 0, End: last }
    options[next[event.key as keyof typeof next]]?.focus()
  }

  return <div className="relative grid w-[min(100%,300px)] min-w-0 gap-1.5 text-[13px] text-muted [&_.avatar]:shrink-0 [&_svg]:shrink-0" ref={picker} onBlur={(event) => {
    if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false)
  }}>
    <span id={labelId}>Agent</span>
    <button ref={trigger} className="group flex min-h-11 w-full items-center gap-2.5 rounded-sm border border-line bg-sidebar px-3 py-2 text-left text-fg hover:bg-raised focus-visible:bg-raised aria-expanded:bg-raised" type="button" aria-labelledby={`${labelId} ${valueId}`}
      aria-haspopup="listbox" aria-expanded={open} aria-controls={listId} onClick={() => setOpen(!open)}
      onKeyDown={(event) => {
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
          event.preventDefault()
          setOpen(true)
        }
      }}>
      {agent && <Avatar agent={agent.appearance ?? avatarStyles[agentIndex % avatarStyles.length]} className="w-6" />}
      <span className="min-w-0 flex-1 truncate" id={valueId}>{agent?.name ?? 'Choose an agent'}{agent?.archived && ' (archived)'}</span>
      <ChevronDown size={16} aria-hidden="true" className="transition-transform group-aria-expanded:rotate-180" />
    </button>
    <div ref={list} id={listId} role="listbox" aria-labelledby={labelId} className="absolute inset-x-0 top-[calc(100%+5px)] z-[2] max-h-[min(16rem,40dvh)] overflow-auto rounded-sm border border-line bg-sidebar p-1 shadow-[0_8px_20px_#0005]"
      hidden={!open} onKeyDown={navigate}>
      {agents.map(({ id, name, appearance, archived }, index) => <button key={id} type="button" role="option" aria-selected={id === selected}
        tabIndex={-1} className="flex min-h-11 w-full items-center gap-2.5 rounded-sm px-2 py-2 text-left text-fg [overflow-wrap:anywhere] hover:bg-raised focus-visible:bg-raised aria-selected:[&_svg]:text-mint" onClick={() => { close(); onSelect(id) }}>
        <Avatar agent={appearance ?? avatarStyles[index % avatarStyles.length]} className="w-6" />
        <span className="min-w-0 flex-1">{name}{archived && ' (archived)'}</span>
        {id === selected && <Check size={16} aria-hidden="true" />}
      </button>)}
    </div>
  </div>
}

export function WorkspaceSettings({ api, agents, selected, wallet, account, accountError, walletSetup, onWalletSetup, onSelect, onAgentUpdate, onAgentDelete, onBack, onChat, onAccount }: SettingsProps) {
  const [panel, setPanel] = useState<Panel>('secrets')
  const agent = agents?.find(({ id }) => id === selected)

  return <div className="mx-auto w-full max-w-[860px] px-[clamp(14px,3vw,28px)] py-[clamp(16px,4vw,44px)]">
    <header className="mb-3 flex items-center justify-between gap-3">
      <h1 className="text-[clamp(22px,3vw,28px)] font-medium tracking-[-0.03em]">Settings</h1>
      <button className={ghostAction} type="button" onClick={onBack}>
        <ArrowLeft size={16} aria-hidden="true" /> Back to workspace
      </button>
    </header>
    <nav className="flex items-center gap-1 overflow-x-auto border-b border-line pb-2" aria-label="Settings sections">
      {panels.map(({ id, name }) => <button key={id} type="button" className={tab} aria-pressed={id === panel} onClick={() => setPanel(id)}>{name}</button>)}
    </nav>
    <div className="grid min-w-0 gap-6 pt-[22px] [&_h2]:text-[17px] [&_h2]:font-medium [&_h2]:tracking-[-0.015em]">
      {panel === 'secrets' ? <SecretSettings api={api} /> : panel === 'notifications'
        ? <><BrowserNotifications key={wallet.address} owner={wallet.address} /><TelegramSettings api={api} /></>
        : panel === 'wallet' ? <>
          <WalletSettings key={wallet.address} wallet={wallet} />
          <AgentWalletSettings api={api} agents={agents} wallet={wallet} progress={walletSetup} onSetup={onWalletSetup} />
        </> : <>
        {panel === 'identity' && <section className={appPanel}>
          <div className={sectionHeading}><h2>Lookout account</h2><span className={tag}>Sepolia</span></div>
          {accountError ? <p className={errorText} role="alert">{accountError}</p>
            : <p className="!text-sm !text-fg">{account?.name || 'Claim an ENS name for your Lookout account.'}</p>}
          <button className={`${pillOutline} self-start`} type="button" onClick={onAccount}>Manage account name in chat</button>
        </section>}
        {!!agents?.length && <SettingsAgentPicker agents={agents} selected={selected} onSelect={onSelect} />}
        {agent ? <AgentSettingsPanel key={`${agent.id}:${panel}`} api={api} agent={agent} panel={panel} wallet={wallet}
          onChat={onChat} onAgentUpdate={onAgentUpdate} onAgentDelete={onAgentDelete} />
          : panel !== 'identity' && <p className={hint} role={agents === null ? 'status' : undefined}>
            {agents === null ? 'Loading agents…' : `Create a bot to view its ${panel === 'policy' ? 'account and policy' : panel}.`}
          </p>}
      </>}
    </div>
  </div>
}

type Detail =
  | { panel: 'memory'; notes: string | null }
  | { panel: 'activity'; runs: Run[]; watch: WatchStatus; connectors: Connector[] }
  | { panel: 'identity'; identity: { name: string; published: boolean } | null }
  | { panel: 'policy'; execution: Execution; approvals: string[] }

function AgentSettingsPanel({ api, agent, panel, wallet, onChat, onAgentUpdate, onAgentDelete }: {
  api: Api; agent: WorkspaceAgent; panel: AgentPanel; wallet: WalletAccessState
  onChat: (prompt: string) => void; onAgentUpdate: (agent: WorkspaceAgent) => void
  onAgentDelete: (id: string) => void
}) {
  const base = `/v1/agents/${agent.id}`
  const [detail, setDetail] = useState<Detail | null>(null)
  const [error, setError] = useState('')
  const [version, setVersion] = useState(0)
  const [clearingMemory, setClearingMemory] = useState(false)
  const [controlBusy, setControlBusy] = useState(false)
  const [controlError, setControlError] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)

  async function saveControl(action: AgentControl) {
    onAgentUpdate(await api<WorkspaceAgent>(`${base}/controls/${action}`, { method: 'POST' }))
    setVersion((current) => current + 1)
  }

  async function changeControl(action: AgentControl) {
    setControlError('')
    setControlBusy(true)
    try {
      await saveControl(action)
      setConfirmDelete(false)
    } catch (cause) {
      setControlError(message(cause))
    } finally {
      setControlBusy(false)
    }
  }

  async function deleteAgent() {
    setControlError('')
    setControlBusy(true)
    try {
      await api(`${base}/delete`, { method: 'POST' })
      onAgentDelete(agent.id)
    } catch (cause) {
      setControlError(message(cause))
    } finally {
      setControlBusy(false)
    }
  }

  async function revokeConnector(connector: Connector) {
    setControlError('')
    setControlBusy(true)
    try {
      await api(`${base}/connectors/${connector}/revoke`, { method: 'POST' })
      setDetail((current) => current?.panel === 'activity'
        ? { ...current, connectors: current.connectors.filter((granted) => granted !== connector) } : current)
      setVersion((current) => current + 1)
    } catch (cause) {
      setControlError(message(cause))
    } finally {
      setControlBusy(false)
    }
  }

  async function revokePaymentApproval(seller: string) {
    setControlError('')
    setControlBusy(true)
    try {
      await api(`${base}/payment-approvals/${encodeURIComponent(seller)}/revoke`, { method: 'POST' })
      setDetail((current) => current?.panel === 'policy'
        ? { ...current, approvals: current.approvals.filter((name) => name !== seller) } : current)
      setVersion((current) => current + 1)
    } catch (cause) {
      setControlError(message(cause))
    } finally {
      setControlBusy(false)
    }
  }

  useEffect(() => {
    const controller = new AbortController()
    const options = { signal: controller.signal }
    let timer: number

    async function load(): Promise<Detail> {
      if (panel === 'identity') return { panel, identity: await api<{ name: string; published: boolean } | null>(`${base}/identity`, options) }
      if (panel === 'policy') {
        const [execution, approvals] = await Promise.all([
          api<Execution>(`${base}/execution`, options),
          api<string[]>(`${base}/payment-approvals`, options),
        ])
        return { panel, execution, approvals }
      }
      if (panel === 'memory') {
        const { notes } = await api<{ notes: string | null }>(`${base}/memory`, options)
        return { panel, notes }
      }
      const [runs, watch, connectors] = await Promise.all([
        api<Run[]>(`${base}/runs`, options),
        api<WatchStatus>(`${base}/watch-status`, options),
        api<Connector[]>(`${base}/connectors`, options),
      ])
      return { panel, runs, watch, connectors }
    }

    async function refresh() {
      try {
        const data = await load()
        if (controller.signal.aborted) return
        setDetail(data)
        setError('')
        if (data.panel === 'activity') {
          const working = data.watch.running || data.runs.some(({ status }) => status === 'running' || status === 'queued')
          timer = window.setTimeout(() => void refresh(), working ? 6000 : 30000)
        }
      } catch (cause) {
        if (!controller.signal.aborted) setError(message(cause))
      }
    }
    void refresh()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [api, base, panel, version])

  async function clearMemory() {
    setClearingMemory(true)
    setError('')
    try {
      await api(`${base}/memory`, { method: 'DELETE' })
      setDetail({ panel: 'memory', notes: null })
    } catch (cause) {
      setError(message(cause))
    } finally {
      setClearingMemory(false)
    }
  }

  return <section className="flex flex-col gap-4">
    {controlError && <p className={errorText} role="alert">{controlError}</p>}
    {error && <div className={errorText} role="alert">{error} <button className={pillOutlineSm} onClick={() => setVersion((current) => current + 1)}>Retry</button></div>}
    {!detail && !error && <p className={hint} role="status">Loading {panels.find(({ id }) => id === panel)?.name.toLowerCase()}…</p>}
    {detail?.panel === 'memory' && <>
      <h2 className="mb-3 !text-[17px] font-medium">Agent memory</h2>
      {detail.notes ? <article className={memoryCard}>
        <div className="min-w-0"><h3>Saved notes</h3><p className="whitespace-pre-wrap">{detail.notes}</p></div>
        <button className={pillOutlineSm} type="button" onClick={() => void clearMemory()} disabled={clearingMemory}>
          {clearingMemory ? 'Clearing…' : 'Clear saved notes'}
        </button>
      </article> : <div className={emptyState}>
        <BookOpen size={21} aria-hidden="true" /><h3>Nothing saved yet</h3>
        <p>Your agent saves lasting goals, preferences, and useful findings here.</p>
      </div>}
    </>}
    {detail?.panel === 'activity' && <>
      <div className={appPanel}>
        <h2>{agent.archived ? 'Archived agent' : agent.paused ? 'Paused agent' : 'Agent controls'}</h2>
        <p>Pausing stops new work and spending. Archiving also hides the agent from your sidebar and Lookout discovery. You can restore it here.</p>
        <div className="flex flex-wrap gap-2">
          {!agent.archived && <button className={pillOutline} type="button" disabled={controlBusy}
            onClick={() => void changeControl(agent.paused ? 'resume' : 'pause')}>{agent.paused ? 'Resume agent' : 'Pause agent'}</button>}
          <button className={pillOutline} type="button" disabled={controlBusy}
            onClick={() => void changeControl(agent.archived ? 'restore' : 'archive')}>{agent.archived ? 'Restore agent' : 'Archive agent'}</button>
          {agent.archived && !confirmDelete && <button className={pillOutline} type="button"
            disabled={controlBusy} onClick={() => setConfirmDelete(true)}>Delete agent</button>}
        </div>
        {agent.archived && confirmDelete && <>
          <p>Delete this agent’s conversation, memory, and run history permanently? Agents with a published identity, governed wallet, or financial records can stay archived.</p>
          <div className="flex flex-wrap gap-2">
            <button className={pillOutline} type="button" disabled={controlBusy} onClick={() => void deleteAgent()}>Confirm permanent deletion</button>
            <button className={pillOutline} type="button" disabled={controlBusy} onClick={() => setConfirmDelete(false)}>Cancel</button>
          </div>
        </>}
      </div>
      <div className={appPanel}>
        <h2>Read-only access</h2>
        {detail.connectors.length ? detail.connectors.map((connector) =>
          <div key={connector} className="flex items-center justify-between gap-2">
            <span>{connectorLabels[connector]}</span>
            <button className={pillOutlineSm} type="button" disabled={controlBusy}
              onClick={() => void revokeConnector(connector)}>Revoke access<span className="sr-only"> to {connectorLabels[connector]}</span></button>
          </div>) : <p>There are no ongoing grants. The agent can request access in chat when it needs it.</p>}
      </div>
      <div className={sectionHeading}><h2>Run history</h2>{agent.threshold_bps !== null &&
        <button className={pillOutline} type="button" disabled={agent.paused} onClick={() => onChat('Evaluate an observed rate')}>Evaluate in chat</button>}</div>
      <WatchSummary watch={detail.watch} threshold={agent.threshold_bps} paused={agent.paused} />
      {!detail.runs.length && <div className={emptyState}><Activity size={23} aria-hidden="true" /><h3>No evaluations yet</h3><p>Completed checks will appear here.</p></div>}
      <div className="grid gap-[9px]" aria-label="Recent evaluations">{detail.runs.map((run) => <ActivityCard key={run.id} run={run} />)}</div>
    </>}
    {detail?.panel === 'identity' && <section className={appPanel}>
      <div className={sectionHeading}><h2>Agent identity</h2><span className={tag}>Sepolia</span></div>
      <p className="!text-sm !text-fg">{detail.identity?.published ? detail.identity.name : 'This agent has no public ENS name yet.'}</p>
      <button className={`${pillOutline} self-start`} type="button" onClick={() => onChat(detail.identity?.published ? 'Update publication' : 'Publish this agent')}>
        {detail.identity?.published ? 'Update publication in chat' : 'Publish in chat'}
      </button>
    </section>}
    {detail?.panel === 'policy' && <>
      <ExecutionSummary execution={detail.execution} onChat={onChat} />
      {!!detail.approvals.length && <div className={appPanel}>
        <h2>Remembered specialist approvals</h2>
        {detail.approvals.map((seller) =>
          <div key={seller} className="flex items-center justify-between gap-2">
            <span className="[overflow-wrap:anywhere]">{seller}</span>
            <button className={pillOutlineSm} type="button" disabled={controlBusy}
              onClick={() => void revokePaymentApproval(seller)}>Revoke<span className="sr-only"> approval for {seller}</span></button>
          </div>)}
      </div>}
      <div className={appPanel}>
        <h2>Spending controls</h2>
        <p>Suspending stops Lookout from submitting new payments and transactions. Existing on-chain permissions and submitted transactions can still take effect.</p>
        <button className={`${pillOutline} self-start`} type="button" disabled={controlBusy || agent.archived}
          onClick={() => void changeControl(agent.spending_suspended ? 'resume_spending' : 'suspend_spending')}>
          {agent.spending_suspended ? 'Resume new spending' : 'Suspend new spending'}
        </button>
      </div>
      {detail.execution.account?.chain_id === 296 && <GovernedWalletOwner address={detail.execution.account.address as Address}
        executor={(detail.execution.payments?.executor_address ?? undefined) as Address | undefined} wallet={wallet} api={api} agentId={agent.id}
        onRevocation={() => saveControl('suspend_spending')} />}
      {detail.execution.payments?.executor_address && !agent.paused && <button className={`${pillOutline} self-start`}
        type="button" onClick={() => onChat('Rotate payment signer')}>Rotate signer in chat</button>}
    </>}
  </section>
}

function WatchSummary({ watch, threshold, paused }: { watch: WatchStatus; threshold: number | null; paused?: boolean }) {
  return <div className={appPanel}>
    <h3>Watch status</h3>
    {watch.watch_summary && <p>{watch.watch_summary}</p>}
    <dl className={factsDl}>
      <dt>Status</dt><dd>{paused ? 'Paused' : watch.running ? 'Checking now' : watch.next_check_at ? 'Scheduled' : 'Idle'}</dd>
      {watch.last_error && <><dt>Last error</dt><dd>{watch.last_error}</dd></>}
      {watch.last_check_at && <><dt>{watch.last_error ? 'Last attempt' : 'Last check'}</dt><dd>{stamp(watch.last_check_at)}</dd></>}
      {!paused && watch.next_check_at && <><dt>Next check</dt><dd>{stamp(watch.next_check_at)}</dd></>}
      {threshold !== null && <><dt>Alert threshold</dt><dd>{rate(threshold)}</dd></>}
    </dl>
  </div>
}

function ExecutionSummary({ execution, onChat }: { execution: Execution; onChat: (prompt: string) => void }) {
  const account = execution.account
  const draft = execution.latest_draft?.terms
  const payment = execution.payments
  const paymentLabels: Record<NonNullable<Execution['payments']>['state'], string> = {
    off: 'Off', draft: 'Draft', legacy: 'Deployment-managed',
    configuring: 'Owner configuration in progress', draft_changed: 'Saved draft differs from on-chain terms',
    expired: 'Expired', revoked: 'Revoked', check_unavailable: 'Couldn’t check the chain or facilitator',
    awaiting_admission: 'Waiting for facilitator admission', suspended: 'Suspended in Lookout', active: 'Active',
  }
  return <>
    <h2 className={settingsH2}>On-chain execution</h2>
    <div className="rounded-md border border-line bg-sidebar">
      <article className={policyRow}>
        <Wallet className="mt-0.5 text-muted" size={19} aria-hidden="true" />
        <div className={policyDetail}>
          <h3>Bloxchain account</h3>
          {account ? <dl>
            <dt>Account</dt><dd title={account.address}>{shortAddress(account.address)}</dd>
            <dt>Signer</dt><dd title={account.signer_address}>{shortAddress(account.signer_address)}</dd>
            <dt>Chain ID</dt><dd>{account.chain_id}</dd>
          </dl> : <p>An account is required to execute transactions.</p>}
        </div>
        <span className="self-start py-0.5 text-[13px] whitespace-nowrap text-muted max-[540px]:col-start-2 max-[540px]:justify-self-start">{account ? 'Provisioned' : 'Not set up'}</span>
      </article>
      <article className={policyRow}>
        <ShieldCheck className="mt-0.5 text-muted" size={19} aria-hidden="true" />
        <div className={policyDetail}>
          <h3>Execution policy</h3>
          {draft ? <dl>
            <dt>Action</dt><dd>{draft.action === 'ask_paid_question' ? 'Ask a paid question' : 'Supply HBAR'}</dd>
            {draft.action === 'ask_paid_question' && <><dt>Allowed seller</dt><dd>{draft.seller_name ?? 'Any external agent'}</dd></>}
            <dt>Approval</dt><dd>{draft.approval === 'delegated' ? 'Delegated signing' : 'Approve each action'}</dd>
            <dt>Per-action limit</dt><dd className="font-mono tabular-nums">{hbar(draft.max_per_action_tinybar)}</dd>
            <dt>Total budget</dt><dd className="font-mono tabular-nums">{hbar(draft.budget_tinybar)}</dd>
            <dt>Expires</dt><dd>{stamp(draft.expires_at)}</dd>
            <dt>Status</dt><dd>{draft.action === 'ask_paid_question' && payment ? paymentLabels[payment.state] : 'Draft'}</dd>
            {draft.action === 'ask_paid_question' && payment?.spent_tinybar !== undefined && payment.state !== 'draft_changed'
              && <><dt>Spent on-chain</dt><dd>{hbar(Number(payment.spent_tinybar))}</dd></>}
          </dl> : <p>Set approval requirements and spending limits in chat.</p>}
        </div>
        <button className={`${ghostAction} -mx-1 -my-1.5 self-start whitespace-nowrap !text-fg max-[540px]:col-start-2 max-[540px]:m-0 max-[540px]:justify-self-start`} type="button" onClick={() => onChat('Draft an execution policy')}>
          <MessageSquare size={16} aria-hidden="true" /> Draft policy in chat
        </button>
      </article>
    </div>
  </>
}
