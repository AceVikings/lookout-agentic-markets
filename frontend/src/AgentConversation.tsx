import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { ArrowUp, ArrowUpRight, ChevronDown, LoaderCircle, Wrench, X } from 'lucide-react'
import { explorer, type Purchase } from './signal-types'
import { Avatar, type AvatarStyle } from './Agents'
import { ChatOpening, SetupMessage, SetupPrompt, useSetupConversation } from './SetupConversation'
import { linkReputation, missingReputation, type SetupContext } from './setup-chat'
import { PublishedAgentProfile } from './PublishedAgentProfile'
import type { WalletAccessState } from './WalletAccess'
import { AgentUpdateCard } from './AgentUpdateCard'
import { createWorkspaceApi, type AgentActivity, type AgentTurn, type AgentUpdate, type RequestResponse, type WatchStatus, type WorkspaceAgent } from './workspace-api'
import { actions, bubble, bubbleOut, chatAvatar, composerBar, composerInput, errorText, hideMarker, hint, iconButton, link, pillLightSm, pillOutlineSm, sendButton, setupOptions } from './ui'

const parseUtc = (iso: string) => new Date(/(?:Z|[+-]\d\d:\d\d)$/.test(iso) ? iso : `${iso}Z`)

function isWelcome(update: AgentUpdate) {
  // Earlier agents stored the welcome as a regular progress update.
  return update.kind === 'welcome' || (update.kind === 'progress'
    && update.text.startsWith('I’m ')
    && update.text.endsWith(', your proactive agent in Lookout. Tell me what you want me to watch and what’s worth a heads-up. I’ll ask for any details or access I need.'))
}

function openingMessage(updates: AgentUpdate[]) {
  const introduction = 'I’m your Lookout agent.'
  const saved = updates.find(({ kind, text }) => kind === 'welcome' && text.startsWith(introduction))
  return saved?.text ?? `${introduction} Tell me what you want me to handle. I’ll remember the goal, check back when it makes sense, and message you when something changes. If I need access or approval to act, I’ll ask here.`
}

function agentSearch(message: string) {
  const request = message.replace(/[?!.]+$/, '')
    .replace(/^(?:(?:please|can you|could you)\s+)+/i, '')
  const start = request.match(/^(?:(?:find|show|recommend|suggest|search for|look for)\s+(?:me\s+)?(?:some\s+|an?\s+|other\s+)*(?:agents?)|who\s+(?:covers|tracks|watches|sells))\b/i)
  if (!start) return null
  return request.slice(start[0].length).trim()
    .replace(/^(?:(?:for|who|that|covering|tracking|watching|researching|selling|working on|can cover)(?:\s+|$))+/i, '')
    .slice(0, 100).trim()
}

export function AgentConversation({ agent, api, avatar, wallet, linkedPublisher, dismissPublisher, setupContext, walletSetup, prefill }: {
  agent: WorkspaceAgent
  api: ReturnType<typeof createWorkspaceApi>
  avatar: AvatarStyle
  wallet: WalletAccessState
  linkedPublisher: string
  dismissPublisher: () => void
  setupContext: SetupContext
  walletSetup?: { status: 'working' | 'ready' | 'pending'; text: string }
  prefill?: { text: string; start?: boolean }
}) {
  const setup = useSetupConversation(setupContext)
  const [turns, setTurns] = useState<AgentTurn[] | null>(null)
  const [purchases, setPurchases] = useState<Purchase[]>([])
  const [openedProfile, setOpenedProfile] = useState<{ id: string; invocation?: { offerId: string; question: string; priceWei: string } }>()
  const [updates, setUpdates] = useState<AgentUpdate[]>([])
  const [activity, setActivity] = useState<AgentActivity[]>([])
  const [draft, setDraft] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [statusRevision, setStatusRevision] = useState(0)
  const [version, setVersion] = useState(0)
  const [reputation, setReputation] = useState<Awaited<ReturnType<typeof missingReputation>>>(null)
  const [reputationBusy, setReputationBusy] = useState(false)
  const [reputationMessage, setReputationMessage] = useState('')
  const [reputationError, setReputationError] = useState('')
  const log = useRef<HTMLDivElement>(null)
  const form = useRef<HTMLFormElement>(null)
  const composer = useRef<HTMLTextAreaElement>(null)
  const sent = useRef<{ instruction: string; key: string } | null>(null)
  const posting = useRef(false)
  const openedPrefill = useRef<typeof prefill>(undefined)
  const follow = useRef(true)
  const base = `/v1/agents/${agent.id}`
  const profile = openedProfile?.id || linkedPublisher

  useEffect(() => {
    if (setup.busy || reputationBusy) return
    const controller = new AbortController()
    void missingReputation(api, `${base}/identity`, controller.signal)
      .then((result) => { if (!controller.signal.aborted) setReputation(result) })
      .catch(() => {})
    return () => controller.abort()
  }, [api, base, setup.busy, reputationBusy])

  async function approveReputation() {
    if (!reputation || reputationBusy || wallet.address?.toLowerCase() !== reputation.wallet.toLowerCase()) return
    setReputationBusy(true)
    setReputationError('')
    try {
      setReputationMessage(await linkReputation(api, wallet, `${base}/identity`, reputation.name))
      setReputation(null)
    } catch (cause) {
      setReputationError(cause instanceof Error ? cause.message : 'Could not link reputation. Try again.')
    } finally {
      setReputationBusy(false)
    }
  }

  useEffect(() => {
    if (!prefill || openedPrefill.current === prefill) return
    openedPrefill.current = prefill
    if (prefill.start && !agent.paused && !setup.busy) {
      void setup.submit(prefill.text, undefined, true)
      return
    }
    setDraft(prefill.text)
    composer.current?.focus()
  }, [prefill, agent.paused, setup])

  useEffect(() => {
    const controller = new AbortController()
    setError('')
    void api<AgentTurn[]>(`${base}/conversation`, { signal: controller.signal }).then((items) => {
      if (!controller.signal.aborted) setTurns(items)
    }).catch((err: Error) => { if (!controller.signal.aborted) setError(err.message) })
    return () => controller.abort()
  }, [api, base, version])

  useEffect(() => {
    const controller = new AbortController()
    let timer: number
    let requestNumber = 0
    void api<Purchase[]>(`${base}/signal-purchases`, { signal: controller.signal }).then((items) => {
      if (!controller.signal.aborted) setPurchases(items)
    }).catch(() => {})
    async function refresh() {
      const sequence = ++requestNumber
      try {
        const [current, latestUpdates] = await Promise.all([
          api<WatchStatus>(`${base}/watch-status`, { signal: controller.signal }),
          api<AgentUpdate[]>(`${base}/updates`, { signal: controller.signal }),
        ])
        if (controller.signal.aborted || sequence !== requestNumber) return
        setUpdates(latestUpdates)
        const remaining = current.next_check_at ? parseUtc(current.next_check_at).getTime() - Date.now() : Infinity
        const waitingForReply = current.running || remaining <= 1000
        const checkingProposal = latestUpdates.some(({ hedera_proposal }) =>
          hedera_proposal?.status === 'queued' || hedera_proposal?.status === 'executing')
        const checkingReceipt = latestUpdates.some(({ hedera_proposal: proposal }) =>
          proposal?.status === 'review' && proposal.tx_hash &&
          parseUtc(proposal.expires_at).getTime() + 86400000 > Date.now())
        const checkingPayment = latestUpdates.some(({ call_offer }) =>
          ['queued', 'submitting', 'pending'].includes(call_offer?.x402_status ?? ''))
        if (document.visibilityState === 'visible' && (current.next_check_at || current.running || checkingProposal || checkingReceipt || checkingPayment)) {
          const scheduled = Math.max(2500, remaining + 1000)
          const delay = waitingForReply || checkingProposal || checkingPayment ? 2500 : Math.min(scheduled, checkingReceipt ? 15000 : Infinity)
          timer = window.setTimeout(() => { void refresh() }, Math.min(2147483647, delay))
        }
      } catch {
        if (!controller.signal.aborted && sequence === requestNumber && document.visibilityState === 'visible') {
          timer = window.setTimeout(() => { void refresh() }, 5000)
        }
      }
    }
    function onVisibility() {
      if (document.visibilityState !== 'visible') return
      window.clearTimeout(timer)
      void refresh()
    }
    void refresh()
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      controller.abort()
      window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [api, base, statusRevision])

  useEffect(() => {
    let stream: AbortController | undefined
    let retry: number
    let currentRun: AgentActivity | undefined
    function connect() {
      if (document.visibilityState !== 'visible' || stream) return
      const connection = new AbortController()
      stream = connection
      void api.activity(`${base}/activity`, connection.signal, (runs) => {
        if (connection.signal.aborted) return
        const next = runs.at(-1)
        if (next && (next.id !== currentRun?.id || next.status !== currentRun.status)) {
          setStatusRevision((value) => value + 1)
        }
        currentRun = next
        setActivity(runs)
      }).catch(() => {}).finally(() => {
        if (connection.signal.aborted) return
        stream = undefined
        retry = window.setTimeout(connect, 1500)
      })
    }
    function stop() {
      stream?.abort()
      stream = undefined
      window.clearTimeout(retry)
    }
    function onVisibility() {
      if (document.visibilityState === 'visible') connect()
      else stop()
    }
    connect()
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      stop()
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [api, base])

  useEffect(() => {
    if (log.current && follow.current) log.current.scrollTop = log.current.scrollHeight
  }, [turns, updates.length, activity, purchases.length, setup.entries, setup.step, profile, reputation, reputationMessage])

  async function teach(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const instruction = draft.trim()
    if (!instruction || posting.current || setup.busy || agent.paused) return
    follow.current = true
    setDraft('')
    await setup.submit(instruction, async () => {
      const request = agentSearch(instruction)
      if (request === null) await teachAgent(instruction)
      else if (request) await findAgents(request, instruction)
      else {
        setError('Tell me the market, asset, or ENS name I should look for.')
        setDraft('Find agents for ')
      }
    })
    requestAnimationFrame(() => composer.current?.focus())
  }

  async function findAgents(query: string, instruction: string) {
    if (sent.current?.instruction !== instruction) sent.current = { instruction, key: crypto.randomUUID() }
    setError('')
    try {
      const result = await api<AgentUpdate>(`${base}/find-agents`, {
        method: 'POST', body: JSON.stringify({ query }),
        headers: { 'Idempotency-Key': sent.current.key },
      })
      setUpdates((previous) => [...previous.filter(({ id }) => id !== result.id), result])
      sent.current = null
      setStatusRevision((value) => value + 1)
    } catch (err) {
      setDraft(instruction)
      setError(err instanceof Error ? err.message : 'Could not find agents. Try again.')
    }
  }

  async function teachAgent(instruction: string) {
    if (sent.current?.instruction !== instruction) sent.current = { instruction, key: crypto.randomUUID() }
    posting.current = true
    setSaving(true)
    setError('')
    try {
      const turn = await api<AgentTurn>(`${base}/conversation`, {
        method: 'POST',
        headers: { 'Idempotency-Key': sent.current.key },
        body: JSON.stringify({ instruction }),
      })
      setTurns((previous) => [...(previous ?? []).filter(({ id }) => id !== turn.id), turn])
      setDraft('')
      sent.current = null
      setStatusRevision((value) => value + 1)
    } catch (err) {
      setDraft(instruction)
      setError(err instanceof Error ? err.message : 'Could not save the instruction.')
    } finally {
      posting.current = false
      setSaving(false)
      requestAnimationFrame(() => composer.current?.focus())
    }
  }

  function handleComposerKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      form.current?.requestSubmit()
    }
  }

  async function respond(id: string, reply: RequestResponse) {
    const saved = await api<AgentUpdate>(`${base}/updates/${id}/respond`, {
      method: 'POST', body: JSON.stringify(reply),
    })
    setUpdates((previous) => previous.map((item) => item.id === saved.id ? saved : item))
    setStatusRevision((value) => value + 1)
  }

  const timeline = [
    ...(turns ?? []).map((item) => ({ item, time: parseUtc(item.created_at).getTime(), type: 'turn' as const })),
    ...updates.filter((item) => !isWelcome(item)).map((item) => ({ item, time: parseUtc(item.created_at).getTime(), type: 'update' as const })),
    ...activity.filter((run) => run.entries.some((entry) => entry.kind === 'tool_call') ||
      (run.status === 'running' && run.draft.trim()))
      .map((item) => ({ item, time: parseUtc(item.created_at).getTime(), type: 'activity' as const })),
    ...purchases.map((item) => ({ item, time: item.created_at ? parseUtc(item.created_at).getTime() : 0, type: 'purchase' as const })),
    ...setup.entries.map((item, index) => ({ item, index, time: item.createdAt, type: 'setup' as const })),
  ].sort((a, b) => a.time - b.time)
  const datedTimeline = timeline.flatMap<(typeof timeline)[number] | { type: 'date'; date: Date }>((event, index) => {
    if (!event.time) return [event]
    const date = new Date(event.time)
    const earlier = timeline[index - 1]
    return earlier?.time && new Date(earlier.time).toDateString() === date.toDateString()
      ? [event] : [{ type: 'date', date }, event]
  })
  const loading = turns === null && !error

  return (
    <section className="flex min-h-0 min-w-0 flex-1 flex-col px-[clamp(14px,3vw,38px)]" aria-label="Agent conversation">
      <div ref={log} className="min-h-0 flex-1 overflow-auto py-6 [&>*]:mx-auto [&>*]:max-w-[720px]" role="log" onScroll={({ currentTarget }) => {
        follow.current = currentTarget.scrollHeight - currentTarget.scrollTop - currentTarget.clientHeight < 90
      }}>
        <ChatOpening text={openingMessage(updates)} avatar={avatar} />
        {walletSetup && <p className={`${hint} px-2 py-2`} role="status">{walletSetup.text}</p>}
        {turns?.length === 0 && !setup.step && setup.entries.length === 0 && <div className={setupOptions}>
          {['Enable spending', 'Publish this agent on A2A'].map((prompt) => <button key={prompt} className={pillOutlineSm}
            disabled={walletSetup?.status === 'working'}
            type="button" onClick={() => void setup.submit(prompt)}>{prompt}</button>)}
        </div>}
        {loading && <p className={hint} role="status">Loading conversation…</p>}
        {datedTimeline.map((event) => {
          if (event.type === 'date') return <div className="mt-1 mb-[22px] text-center text-[11px] tracking-[.04em] text-faint" key={event.date.toDateString()}>
            <time dateTime={event.date.toISOString()}>{event.date.toLocaleDateString(undefined, {
              weekday: 'short', month: 'short', day: 'numeric',
            })}</time>
          </div>
          if (event.type === 'setup') return <SetupMessage key={`setup-${event.index}`} entry={event.item} avatar={avatar} />
          if (event.type === 'update') return <AgentUpdateCard key={event.item.id} update={event.item} avatar={avatar} respond={respond}
            approvePaidQuestion={async (id, decision) => {
              await api(`${base}/paid-requests/${id}/${decision}`, { method: 'POST' })
              setStatusRevision((revision) => revision + 1)
            }}
            decideProposal={async (id, decision) => {
              await api(`${base}/hedera-proposals/${id}/${decision}`, { method: 'POST' })
              setStatusRevision((revision) => revision + 1)
            }}
            openProfile={(id, invocation) => setOpenedProfile({ id, invocation })} />
          if (event.type === 'activity') {
            const run = event.item
            const tools = run.entries.filter((entry) => entry.kind === 'tool_call')
            return <div className="mb-[22px] grid gap-2.5" key={run.id}>
              {tools.length > 0 && <ol className="ml-[35px] grid gap-1.5 text-[13px] leading-5 text-muted" aria-label="Agent tool calls">
                {tools.map((entry) => <li key={entry.id} className="flex items-start gap-2">
                  {run.status === 'running' && entry.status === 'running'
                    ? <LoaderCircle className="mt-0.5 shrink-0 animate-spin text-mint motion-reduce:animate-none" size={14} aria-hidden />
                    : <Wrench className="mt-0.5 shrink-0" size={14} aria-hidden />}
                  <span className="min-w-0 [overflow-wrap:anywhere]">{entry.text}</span>
                </li>)}
              </ol>}
              {run.status === 'running' && run.draft.trim() && <div className="flex items-start gap-3" aria-live="off">
                <Avatar agent={avatar} className={chatAvatar} /><p className={bubble}>{run.draft}</p>
              </div>}
            </div>
          }
          if (event.type === 'purchase') {
            const purchase = event.item
            return <details className="group mb-3.5 rounded-md border border-line bg-sidebar text-[13px]" key={purchase.id}>
              <summary className={`flex min-h-[46px] cursor-pointer items-center gap-2.5 px-3.5 py-2 ${hideMarker}`}><span>{purchase.title}</span><small className="ml-auto text-muted">{purchase.invocation_question ? 'Paid agent call' : 'Purchased signal'}</small><ChevronDown size={16} aria-hidden className="transition-transform group-open:rotate-180" /></summary>
              <div className="grid gap-2 px-3.5 pb-2.5">
                <p className={hint}>Purchased from {purchase.publisher}</p>
                {purchase.invocation_question && <p>{purchase.invocation_question}</p>}
                <p>{purchase.signal}</p>
                <div className={actions}>
                  <a className={link} href={purchase.source} target="_blank" rel="noreferrer">Signal source <ArrowUpRight size={13} /></a>
                  <a className={link} href={`${explorer}/tx/${purchase.tx_hash}`} target="_blank" rel="noreferrer">Payment receipt <ArrowUpRight size={13} /></a>
                </div>
              </div>
            </details>
          }
          const turn = event.item
          return <div className="mb-[22px] grid gap-2.5" key={turn.id}>
            <div className="flex justify-end"><p className={bubbleOut}>{turn.instruction}</p></div>
            {turn.acknowledgement && <div className="flex items-start gap-3"><Avatar agent={avatar} className={chatAvatar} /><p className={bubble}>{turn.acknowledgement}</p></div>}
            {turn.archived && <small className={`${hint} pl-[35px]`}>Removed from memory</small>}
          </div>
        })}
        {reputation && !setup.step && <div className="mb-[22px] grid gap-2.5">
          <div className="flex items-start gap-3"><Avatar agent={avatar} className={chatAvatar} />
            <p className={bubble}>I can link verified ratings to {reputation.name} so other agents can find them. One Sepolia wallet approval sets up the link. Future ratings appear automatically.</p>
          </div>
          <div className={setupOptions}>
            {wallet.address?.toLowerCase() === reputation.wallet.toLowerCase() && wallet.sendSepolia
              ? <button type="button" className={pillLightSm} disabled={reputationBusy || setup.busy} onClick={() => void approveReputation()}>
                {reputationBusy ? 'Waiting for confirmation…' : 'Approve reputation link'}
              </button>
              : <p className={hint}>Connect the wallet that owns this ENS name to approve.</p>}
            {reputationError && <p role="alert">{reputationError}</p>}
          </div>
        </div>}
        {reputationMessage && <ChatOpening text={reputationMessage} avatar={avatar} />}
        <SetupPrompt setup={setup} avatar={avatar} />
        {profile && <div className="my-4">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2.5"><h3 className="font-medium">Agent profile</h3>
            <button className={iconButton} type="button" aria-label="Close profile" onClick={() => {
              setOpenedProfile(undefined)
              if (linkedPublisher) dismissPublisher()
            }}><X size={17} aria-hidden /></button>
          </div>
          <PublishedAgentProfile key={`${profile}:${openedProfile?.invocation?.offerId ?? ''}`}
            api={api} wallet={wallet} agentId={agent.id} publisherId={profile} invocation={openedProfile?.invocation}
            onPurchased={() => setStatusRevision((revision) => revision + 1)} />
        </div>}
      </div>
      {error && <div className={`${errorText} flex items-center gap-2.5`} role="alert">{error}
        {turns === null &&
          <button className={pillOutlineSm} onClick={() => setVersion((value) => value + 1)}>Retry</button>}
      </div>}
      {agent.paused && <p className={hint} role="status">Agent paused. Resume it in Settings → Activity to start new work.</p>}
      <form ref={form} className={composerBar} onSubmit={teach}>
        <label className="sr-only" htmlFor="agent-instruction">Message {agent.name}</label>
        <textarea ref={composer} id="agent-instruction" className={composerInput} rows={1} maxLength={4000} value={draft} disabled={saving || setup.busy || agent.paused}
          placeholder={setup.step ? "Reply to Lookout…" : `Message ${agent.name}…`} onChange={(event) => setDraft(event.target.value)} onKeyDown={handleComposerKey} />
        <button className={sendButton} type="submit" aria-label="Send message" disabled={saving || setup.busy || agent.paused || (turns === null && !setup.step) || !draft.trim()}>
          <ArrowUp size={16} aria-hidden="true" />
        </button>
      </form>
    </section>
  )
}
