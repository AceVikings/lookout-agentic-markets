import { useState, type FormEvent } from 'react'
import { ArrowUpRight, KeyRound, MessageCircle, Search, ShieldCheck } from 'lucide-react'
import { formatEther } from 'viem'
import { Avatar, type AvatarStyle } from './Agents'
import { connectorLabels, type AgentUpdate, type PaidQuestionDecision, type RequestResponse } from './workspace-api'
import { reputationLabel } from './signal-types'
import { bubble, bubbleOut, cardHeading, cardText, chatAvatar, errorText, hint, link, mono, pillLightSm, pillOutlineSm, reply, turn, updateCard, updateReply, updateState, updateTitle } from './ui'

export function AgentUpdateCard({ update, avatar, respond, openProfile, decideProposal, approvePaidQuestion }: {
  update: AgentUpdate
  avatar: AvatarStyle
  respond: (id: string, reply: RequestResponse) => Promise<void>
  openProfile: (id: string, invocation?: { offerId: string; question: string; priceWei: string }) => void
  decideProposal: (id: string, decision: 'approve' | 'decline') => Promise<void>
  approvePaidQuestion: (id: string, decision: PaidQuestionDecision) => Promise<void>
}) {
  const [answer, setAnswer] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [rememberApproval, setRememberApproval] = useState(false)
  const access = update.kind === 'access'
  const request = access || update.kind === 'information'
  const resolved = update.response !== null
  const Icon = access ? KeyRound : MessageCircle

  async function send(reply: RequestResponse) {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      await respond(update.id, reply)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not send the response.')
    } finally {
      setBusy(false)
    }
  }

  function answerQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (answer.trim()) void send({ answer: answer.trim() })
  }

  if (update.hedera_proposal) {
    const proposal = update.hedera_proposal
    const expired = proposal.status === 'proposed' && Date.parse(proposal.expires_at) <= Date.now()
    const status = {
      proposed: expired ? 'Expired' : 'Approval required',
      research_only: 'Research only',
      queued: 'Approved · queued',
      executing: 'Verifying execution',
      confirmed: 'Confirmed',
      declined: 'Declined',
      review: 'Needs review',
      reverted: 'Reverted on Hedera',
      unavailable: 'Execution unavailable',
    }[proposal.status]
    async function decide(decision: 'approve' | 'decline') {
      setBusy(true)
      setError('')
      try {
        await decideProposal(proposal.id, decision)
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : 'Couldn’t save the transaction decision.')
      } finally {
        setBusy(false)
      }
    }
    return <article className={updateCard} aria-label="Hedera transaction proposal">
      <div className={updateTitle}><ShieldCheck size={17} aria-hidden />
        {proposal.action === 'bloxchain_deposit' ? 'Hedera Testnet' : 'Hedera research'}
        <span className={updateState}>{status}</span></div>
      <h3 className={cardHeading}>{proposal.title}</h3>
      <p className={cardText}>{proposal.rationale}</p>
      {proposal.amount_tinybar !== null && <p className={hint}>{proposal.amount_tinybar / 100_000_000} HBAR</p>}
      {proposal.account && <p className={`${hint} ${mono}`}>Bloxchain account {proposal.account}</p>}
      {proposal.tx_hash && <a className={link} href={`https://hashscan.io/testnet/transaction/${proposal.tx_hash}`}
        target="_blank" rel="noreferrer">View on HashScan <ArrowUpRight size={14} aria-hidden /></a>}
      {proposal.status === 'proposed' && !expired && <div className="flex flex-wrap items-end gap-2">
        <button className={pillLightSm} type="button" disabled={busy} onClick={() => void decide('approve')}>Approve 0.01 HBAR deposit</button>
        <button className={pillOutlineSm} type="button" disabled={busy} onClick={() => void decide('decline')}>Decline</button>
      </div>}
      {error && <p className={errorText} role="alert">{error}</p>}
    </article>
  }

  if (update.discovery) {
    const { matches, requested } = update.discovery
    return <div className={turn}>
      {requested && <div className="flex justify-end"><p className={bubbleOut}>Find agents for {update.text}</p></div>}
      <article className={updateCard} aria-label="Agent recommendations">
        <div className={updateTitle}><Search size={17} aria-hidden /> {requested ? 'Agent matches' : 'Agents worth a look'}</div>
        {matches.length === 0 ? <p className={cardText}>I couldn’t find a published agent for “{update.text}”. Try an asset, market, or ENS name.</p>
          : <>
            {!requested && <p className={cardText}>I found agents covering {update.text}.</p>}
            <div className="grid gap-2">{matches.map((match) => <article className="flex flex-col items-start justify-between gap-2 border-t border-line py-2.5 min-[480px]:flex-row min-[480px]:gap-3" key={match.id}>
              <div className="min-w-0 [overflow-wrap:anywhere]"><h3 className="text-sm font-medium">{match.name}</h3><p className={hint}>{match.context || match.title}</p>
                {match.reputation && <small className={hint}>{reputationLabel(match.reputation)}</small>}
              </div>
              {match.a2a || match.mcp ? <div className="flex flex-wrap gap-2">
                {match.a2a && <a className={link} href={match.a2a} target="_blank" rel="noreferrer">A2A endpoint <ArrowUpRight size={13} aria-hidden /></a>}
                {match.mcp && <a className={link} href={match.mcp} target="_blank" rel="noreferrer">MCP endpoint <ArrowUpRight size={13} aria-hidden /></a>}
              </div> : <button className={pillOutlineSm} type="button" onClick={() => openProfile(match.id)}>View profile<span className="sr-only"> for {match.name}</span></button>}
            </article>)}</div>
          </>}
      </article>
    </div>
  }

  if (update.kind === 'signal' && update.response) {
    const publisherId = update.response
    return <article className={updateCard} aria-label="Recommended agent">
      <div className={updateTitle}><Search size={17} aria-hidden /> Recommended agent</div>
      <p className={cardText}>{update.text}</p>
      <button className={pillOutlineSm} type="button" onClick={() => openProfile(publisherId)}>View profile</button>
    </article>
  }

  if (update.call_offer) {
    const offer = update.call_offer
    const x402 = offer.x402_id
    const status = offer.x402_status
    async function decidePayment(decision: PaidQuestionDecision) {
      if (!x402 || busy) return
      setBusy(true)
      setError('')
      try {
        await approvePaidQuestion(x402, decision)
        setRememberApproval(false)
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : 'Could not save your payment decision.')
      } finally { setBusy(false) }
    }
    return <article className={updateCard} aria-label="Paid agent call">
      <div className={updateTitle}><MessageCircle size={17} aria-hidden /> Call {offer.name}</div>
      <p className={cardText}>{update.text}</p>
      {x402 ? <>
        <p className={hint}>{(offer.amount_tinybar ?? 0) / 100_000_000} HBAR · Hedera Testnet · x402</p>
        {status === 'unavailable' || status === 'approval' || status === 'blocked' ? <>
          {status === 'unavailable' && <p className={hint}>Activate a Bloxchain policy before paying for this question.</p>}
          {rememberApproval && <p className={hint}>Future payments to {offer.name} can proceed under this policy’s limits until it expires or you revoke the approval.</p>}
          <div className="flex flex-wrap gap-2">
            {status !== 'unavailable' && <>
              <button className={pillLightSm} type="button" disabled={busy} onClick={() => void decidePayment('approve')}>Approve once</button>
              <button className={pillOutlineSm} type="button" disabled={busy} onClick={() => rememberApproval
                ? void decidePayment('always') : setRememberApproval(true)}>{rememberApproval ? 'Confirm ongoing approval' : 'Always approve this specialist'}</button>
            </>}
            <button className={pillOutlineSm} type="button" disabled={busy} onClick={() => void decidePayment('deny')}>Deny</button>
          </div>
        </>
            : <p role="status" className={hint}>{status === 'completed' ? 'Answered'
              : status === 'denied' ? 'Denied'
              : status === 'answer_failed' ? 'Paid · answer unavailable'
              : status === 'payment_review' ? 'Payment needs review' : 'Checking the policy and payment…'}</p>}
        {status === 'queued' && <button className={pillOutlineSm} type="button" disabled={busy}
          onClick={() => void decidePayment('deny')}>Deny before submission</button>}
        {error && <p role="alert" className={errorText}>{error}</p>}
        {offer.x402_transaction && <a className={link}
          href={`https://hashscan.io/testnet/transaction/${offer.x402_transaction.replace('@', '-').replace(/\.(\d+)$/, '-$1')}`}
          target="_blank" rel="noreferrer">View x402 receipt <ArrowUpRight size={14} aria-hidden /></a>}
      </> : <button className={pillOutlineSm} type="button"
        onClick={() => openProfile(offer.listing_id, { offerId: update.id, question: update.text, priceWei: offer.price_wei })}>
        Review payment · {formatEther(BigInt(offer.price_wei))} ETH
      </button>}
    </article>
  }

  if (!request) {
    return <div className={turn}><div className={reply}>
      <Avatar agent={avatar} className={chatAvatar} /><p className={bubble}>{update.text}</p>
    </div></div>
  }

  return (
    <article className={updateCard} aria-label={access ? 'Access request' : 'Agent question'}>
      <div className={updateTitle}>
        <Icon size={17} aria-hidden="true" />
        <span>{access ? 'Access request' : 'Question for you'}</span>
        <span className={updateState}>{resolved ? 'Responded' : 'Waiting for you'}</span>
      </div>
      {access && update.connector && <h3 className={cardHeading}>{connectorLabels[update.connector]} <small className="ml-1.5 text-xs font-normal text-muted">Read only</small></h3>}
      <p className={cardText}>{update.text}</p>
      {resolved && <div className={updateReply}>
        {access ? (update.response === 'allow_always' ? 'Approved for ongoing checks' : update.response === 'allow' ? 'Approved for this step' : 'Declined') : update.response}
      </div>}
      {access && !resolved && <div className="flex flex-wrap items-end gap-2">
        <button className={pillLightSm} disabled={busy} onClick={() => void send({ decision: 'allow' })}>Allow for this step</button>
        <button className={pillOutlineSm} disabled={busy} onClick={() => void send({ decision: 'allow_always' })}>Allow ongoing checks</button>
        <button className={pillOutlineSm} disabled={busy} onClick={() => void send({ decision: 'decline' })}>Decline</button>
      </div>}
      {!access && !resolved && <form className="flex flex-wrap items-end gap-2" onSubmit={answerQuestion}>
        <label className="sr-only" htmlFor={`answer-${update.id}`}>Answer the agent’s question</label>
        <textarea id={`answer-${update.id}`} className="min-w-40 flex-1 rounded-md border border-line bg-canvas p-2 text-[13px]" rows={2} maxLength={4000} placeholder="Add the detail your agent asked for…"
          value={answer} onChange={(event) => setAnswer(event.target.value)} disabled={busy} />
        <button className={pillLightSm} type="submit" disabled={busy || !answer.trim()}>Send answer</button>
      </form>}
      {error && <p className={errorText} role="alert">{error}</p>}
    </article>
  )
}
