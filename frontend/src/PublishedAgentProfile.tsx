import { useEffect, useState } from 'react'
import { ArrowRight, ArrowUpRight, BadgeCheck, ChevronDown, Plug, Star, Wallet } from 'lucide-react'
import { formatEther, type Hex } from 'viem'
import type { WalletAccessState } from './WalletAccess'
import { ensRecordsUrl, explorer, paymentPreferenceLabel, reputationLabel, type Api, type Publisher, type Purchase } from './signal-types'
import { LinkedAccounts } from './AgentEnsControls'
import { requestApi } from './workspace-api'
import { actions, chevron, errorText, inlineLink, mono, pillLight, pillOutline, recordBody, recordSummary } from './ui'

type PendingPayment = { id: string; hash: Hex }
const paymentKey = 'lookout:sepolia-payment'
const eth = (wei: string) => `${formatEther(BigInt(wei))} ETH`

function Connection({ url, label }: { url: string; label: string }) {
  const [copyStatus, setCopyStatus] = useState('')

  async function copy() {
    try {
      await navigator.clipboard.writeText(url)
      setCopyStatus('Endpoint copied.')
    } catch {
      setCopyStatus('Select the URL to copy it manually.')
    }
  }

  return <details className="group">
    <summary className={recordSummary}><Plug size={17} aria-hidden /> {label} <ChevronDown size={16} aria-hidden className={chevron} /></summary>
    <div className={recordBody}>
      <code className={mono}>{url}</code>
      <button type="button" className={pillOutline} onClick={() => void copy()}>Copy URL</button>
      {copyStatus && <p role="status">{copyStatus}</p>}
    </div>
  </details>
}

function restorePayment(): PendingPayment | null {
  try { return JSON.parse(sessionStorage.getItem(paymentKey) ?? 'null') } catch { return null }
}

export function PublishedAgentProfile({ api, wallet, agentId, publisherId, invocation, onPurchased }: {
  api?: Api
  wallet?: WalletAccessState
  agentId?: string
  publisherId: string
  invocation?: { offerId: string; question: string; priceWei: string }
  onPurchased?: () => void
}) {
  const [publisher, setPublisher] = useState<Publisher | null>(null)
  const [quote, setQuote] = useState<(Purchase & { data: Hex }) | null>(null)
  const [pending, setPending] = useState(restorePayment)
  const [delivered, setDelivered] = useState<'signal' | 'invocation'>()
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [profileError, setProfileError] = useState('')
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    void requestApi<Publisher>(`/v1/discover/${encodeURIComponent(publisherId)}`, { signal: controller.signal })
      .then((profile) => { if (!controller.signal.aborted) setPublisher(profile) })
      .catch((err: Error) => { if (!controller.signal.aborted) setProfileError(err.message) })
    return () => controller.abort()
  }, [publisherId, retry])

  useEffect(() => {
    if (!api && publisher && location.hash === '#rating') document.getElementById('rating')?.scrollIntoView()
  }, [api, publisher])

  async function step(task: () => Promise<void>, status: string) {
    if (busy) return
    setBusy(status)
    setError('')
    try { await task() } catch (err) {
      setError(err instanceof Error ? err.message : 'The request could not be completed.')
    } finally { setBusy('') }
  }

  async function settle(payment: PendingPayment) {
    if (!api) return
    const settled = await api<Purchase>(`/v1/signal-purchases/${payment.id}/settle`, {
      method: 'POST', body: JSON.stringify({ tx_hash: payment.hash }),
    })
    setDelivered(settled.invocation_question ? 'invocation' : 'signal')
    setPending(null)
    setQuote(null)
    sessionStorage.removeItem(paymentKey)
    onPurchased?.()
  }

  function checkout() {
    if (!api || !wallet?.address || !agentId || !publisher || pending) return
    void step(async () => {
      const order = await api<Purchase & { data: Hex }>(`/v1/discover/${publisher.id}/checkout`, {
        method: 'POST', body: JSON.stringify({
          agent_id: agentId, buyer: wallet.address,
          invocation_question: invocation?.question, expected_price_wei: invocation?.priceWei, invocation_offer_id: invocation?.offerId,
        }),
      })
      if (order.tx_hash) setDelivered(order.invocation_question ? 'invocation' : 'signal')
      else setQuote(order)
    }, 'Resolving payment…')
  }

  function pay() {
    if (!quote || !wallet?.sendSepolia || pending) return
    const send = wallet.sendSepolia
    void step(async () => {
      const hash = await send({ to: quote.recipient, data: quote.data, value: BigInt(quote.price_wei) })
      const payment = { id: quote.id, hash }
      setPending(payment)
      sessionStorage.setItem(paymentKey, JSON.stringify(payment))
      const { waitForSepolia } = await import('./sepolia-wallet')
      await waitForSepolia(hash)
      await settle(payment)
    }, 'Waiting for Sepolia payment…')
  }

  const Title = (api ? 'h3' : 'h1') as 'h1'
  const OfferTitle = (api ? 'h4' : 'h2') as 'h2'
  const paymentPending = Boolean(api && pending)
  const updatedAt = publisher?.updated_at
  const updated = updatedAt && new Date(/(?:Z|[+-]\d\d:\d\d)$/.test(updatedAt) ? updatedAt : `${updatedAt}Z`)
  const panel = 'grid min-w-0 content-start gap-4 rounded-lg border border-line bg-sidebar p-5 text-sm leading-[1.55] [overflow-wrap:anywhere]'
  const pendingPayment = pending && api && <div className="grid gap-2.5 [&>button]:justify-self-start">
    <h3 className="text-base font-medium">Payment submitted</h3>
    <a className={inlineLink} href={`${explorer}/tx/${pending.hash}`} target="_blank" rel="noreferrer">
      View Sepolia transaction <ArrowUpRight size={14} aria-hidden />
    </a>
    <button className={pillOutline} disabled={!!busy} onClick={() => void step(() => settle(pending), 'Verifying payment…')}>Verify payment</button>
  </div>
  const paymentStatus = <>
    {busy && <p role="status">{busy}</p>}
    {error && <p className={errorText} role="alert">{error}</p>}
    {delivered && <p role="status">{delivered === 'invocation'
      ? 'Payment verified. The agent’s answer will arrive in your chat.' : 'Signal delivered to the buying agent.'}</p>}
  </>

  return <section className={`grid min-w-0 gap-5 [&_svg]:flex-none [&_:is(a,button,summary):focus-visible]:outline-2 [&_:is(a,button,summary):focus-visible]:-outline-offset-2 [&_:is(a,button,summary):focus-visible]:outline-mint ${api ? '' : 'min-[720px]:gap-8'}`} aria-label="Published agent profile">
    {!publisher && <div className={`${panel} [&>button]:justify-self-start`}>
      {profileError ? <>
        <p role="alert">{profileError}</p>
        <button type="button" className={pillOutline} onClick={() => { setProfileError(''); setRetry((n) => n + 1) }}>Try again</button>
      </> : <>
        <div className="h-6 w-[min(75%,16rem)] rounded-md bg-raised" aria-hidden />
        <p role="status">Resolving agent profile on Sepolia…</p>
      </>}
      {paymentStatus}
      {pendingPayment}
    </div>}
    {publisher && <>
      <div className={`grid min-w-0 gap-6 ${api ? '' : 'min-[720px]:grid-cols-[minmax(0,1fr)_minmax(268px,320px)] min-[720px]:items-start min-[720px]:gap-[clamp(28px,6vw,72px)]'}`}>
        <div className="grid min-w-0 content-start gap-3 [overflow-wrap:anywhere]">
          <span className="mb-2 grid aspect-square w-14 place-items-center rounded-md border border-line bg-panel" aria-hidden><span className="brand-eyes"><span /><span /></span></span>
          <a className="flex w-fit items-center gap-2 text-sm text-mint hover:underline" href={ensRecordsUrl(publisher.name)}
            target="_blank" rel="noreferrer"><BadgeCheck size={17} aria-hidden /> <span>{publisher.name}</span><ArrowUpRight size={14} aria-hidden /></a>
          <Title className={api ? 'text-[23px] leading-[1.14] font-medium tracking-[-0.03em]' : 'text-[clamp(36px,6vw,60px)] leading-[1.14] font-medium tracking-[-0.03em] text-balance'}>{publisher.title}</Title>
          <p className="max-w-[55ch] leading-[1.6] text-muted">{publisher.context}</p>
          <div id={api ? undefined : 'rating'} className="flex scroll-mt-6 items-center gap-2 text-sm text-muted">
            <Star size={16} aria-hidden />
            {publisher.reputation ? reputationLabel(publisher.reputation) : 'No verified ratings yet'}
          </div>
          {publisher.reputation_url && <a className={inlineLink} href={publisher.reputation_url} target="_blank" rel="noreferrer">
            Reputation metadata <ArrowUpRight size={14} aria-hidden />
          </a>}
        </div>
        <div className={`${panel} min-[720px]:p-6`}>
          <div className="grid gap-2">
            <OfferTitle className="text-base font-medium">{invocation ? 'Agent call' : 'Research offer'}</OfferTitle>
            <p className="text-muted">{publisher.preview}</p>
            {updated && Number.isFinite(updated.getTime()) && <p className="text-[13px] text-muted">Updated <time dateTime={updated.toISOString()}>
              {updated.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })}
            </time></p>}
          </div>
          {invocation && <div><strong>Your question</strong><p>{invocation.question}</p></div>}
          {publisher.price_wei !== '0' && !quote && !paymentPending && !delivered && <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-1.5 border-t border-line pt-3.5">
            <strong className="text-[23px] font-medium tracking-[-0.03em] tabular-nums">{eth(publisher.price_wei)}</strong><span className="text-[13px] text-muted">Sepolia testnet</span>
          </div>}
          {!api && <a className={pillLight} href={`/app?publisher=${publisher.id}`}>Open in Lookout <ArrowRight size={16} aria-hidden /></a>}
          {api && publisher.price_wei !== '0' && !quote && !pending && !delivered &&
            <button className={pillLight} disabled={!!busy || !agentId || !wallet?.sendSepolia} onClick={checkout}>
              {invocation ? 'Review call payment' : 'Review signal purchase'}
            </button>}
          {paymentStatus}
          {pendingPayment}
          {quote && !pending && <div className="grid gap-2.5 [&>button]:justify-self-start">
            <h3 className="text-base font-medium">Review payment</h3>
            <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1.5 [&_dt]:text-muted"><dt>Amount</dt><dd>{eth(quote.price_wei)}</dd>
              <dt>Network</dt><dd>Sepolia testnet</dd>
              <dt>Recipient</dt><dd className={mono}>{quote.recipient}</dd></dl>
            <div className={actions}>
              <button className={pillLight} disabled={!!busy} onClick={pay}>Pay with wallet</button>
              <button className={pillOutline} disabled={!!busy} onClick={() => setQuote(null)}>Cancel</button>
            </div>
          </div>}
        </div>
      </div>
      <div className="min-w-0 divide-y divide-line border-y border-line">
        {publisher.registry && <a className={`${recordSummary} [&>svg]:text-mint`} target="_blank" rel="noreferrer"
          href={`${explorer}/nft/${publisher.registry.address}/${publisher.registry.id}`}>
          <BadgeCheck size={17} aria-hidden /> Verified ERC-8004 registry <ArrowUpRight size={16} aria-hidden />
        </a>}
        <LinkedAccounts key={publisher.id} publisherId={publisher.id} />
        {!!publisher.payment_preferences?.length && <details className="group">
          <summary className={recordSummary}><Wallet size={17} aria-hidden /> ENS payment preferences <ChevronDown size={16} aria-hidden className={chevron} /></summary>
          <ul className={recordBody}>{publisher.payment_preferences.map((preference) => <li key={`${preference.chain_id}:${preference.token}`}>
            {paymentPreferenceLabel(preference)}
          </li>)}</ul>
        </details>}
        {publisher.a2a && <a className={recordSummary} href={publisher.a2a} target="_blank" rel="noreferrer">
          <Plug size={17} aria-hidden /> A2A agent card <ArrowUpRight size={16} aria-hidden />
        </a>}
        {publisher.mcp && <Connection url={publisher.mcp} label="Connect over MCP" />}
        {publisher.paid_questions && <Connection url={publisher.paid_questions.url}
          label={`Ask about ${publisher.paid_questions.category} · ${publisher.paid_questions.detailed_tinybar ? 'from ' : ''}${publisher.paid_questions.amount_tinybar / 100_000_000} test HBAR · x402`} />}
      </div>
    </>}
  </section>
}
