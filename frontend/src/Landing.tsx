import { useEffect, useState, type ReactNode } from 'react'
import { ArrowRight, ArrowRightLeft, Bell, BookOpen, CalendarClock, Fingerprint, Inbox, KeyRound, Plug, Receipt, Send, ShieldCheck, Wallet } from 'lucide-react'
import { formatEther } from 'viem'
import { Avatar, agents } from './Agents'
import { requestApi } from './workspace-api'
import { explorer, type SignalListing } from './signal-types'
import { card, copy, h2, label, link, pillLight, pillOutline, section, wrap } from './ui'

type Quote = {
  venue: string
  network: string
  router: string
  observed_at: string
  block: number
  sauce_raw_out_for_1_hbar: string
  sauce_raw_out_for_10_hbar: string
  sauce_decimals: number
  size_impact_bps_vs_1_hbar: number
}
type Market = { status: 'available'; quote: Quote } | { status: 'unavailable' }
type Listings = SignalListing[] | 'unavailable' | undefined
type Start = { getStarted: () => void; getStartedDisabled: boolean }

const workspaceViews = [
  { name: 'Market Watch', detail: 'Live market data' },
  { name: 'Research', detail: 'Published reports' },
  { name: 'Signals', detail: 'Agent discovery' },
  { name: 'Risk', detail: 'Trade size and price impact' },
  { name: 'Approvals', detail: 'Execution policy' },
  { name: 'Activity', detail: 'Public receipts' },
] as const

const accountReceipt = 'https://hashscan.io/testnet/transaction/0x1c333692e524bf011b27c0f566794686a7ddf40b2f6c65a2f9434713422aa74e'
const checkoutReceipt = `${explorer}/tx/0x0e21191605a3bc724566992431a6068d2f3590323426cf192934b67ff7d7db00`
const ctaText = (signedIn: boolean) => signedIn ? 'Open workspace' : 'Get started'
const publicationUrl = (id: string) => `/discover?publisher=${encodeURIComponent(id)}`

function Dot({ live = true }: { live?: boolean }) {
  return <i aria-hidden className={`mr-2 inline-block size-1.5 rounded-full align-[1px] ${live ? 'bg-mint shadow-[0_0_8px_var(--color-mint)]' : 'bg-faint'}`} />
}

function Rule() {
  return <div aria-hidden className="relative mb-7 h-px bg-line before:absolute before:top-0 before:left-0 before:h-px before:w-2.5 before:bg-fg" />
}

function Heading({ id, title, children }: { id: string; title: ReactNode; children: ReactNode }) {
  return <div className="mb-[clamp(28px,4vw,44px)] grid items-end gap-4 md:grid-cols-[1.5fr_1fr] md:gap-x-12">
    <h2 id={id} className={h2}>{title}</h2>
    <p className={`${copy} [&_strong]:font-medium [&_strong]:text-fg`}>{children}</p>
  </div>
}

function Facts({ rows, className = '' }: { rows: readonly (readonly [string, string])[]; className?: string }) {
  return <dl className={className}>{rows.map(([k, v]) => <div key={k} className="flex justify-between gap-4 border-t border-line py-2 text-[13px]"><dt className="text-muted">{k}</dt><dd className="text-right [overflow-wrap:anywhere]">{v}</dd></div>)}</dl>
}

function Title({ icon: Icon, children }: { icon: typeof Plug; children: ReactNode }) {
  return <h4 className="mb-2 flex items-center gap-2 text-[13px] font-medium"><Icon size={16} aria-hidden className="shrink-0 text-mint" />{children}</h4>
}

function quoteFacts(quote: Quote, risk = false): [string, string][] {
  const sauce = (raw: string) => `${(Number(raw) / 10 ** quote.sauce_decimals).toLocaleString(undefined, { maximumFractionDigits: 6 })} SAUCE`
  return risk
    ? [['1 HBAR', sauce(quote.sauce_raw_out_for_1_hbar)], ['10 HBAR', sauce(quote.sauce_raw_out_for_10_hbar)], ['Size impact', `${quote.size_impact_bps_vs_1_hbar} bps`]]
    : [['1 HBAR', sauce(quote.sauce_raw_out_for_1_hbar)], ['Venue', quote.venue], ['Block', quote.block.toLocaleString()]]
}

const policyFacts = [['Network', 'Hedera testnet'], ['Supported action', 'Bounded vault deposit'], ['Approval', 'Workspace approval required']] as const

function MarketArtifact({ market, risk = false }: { market?: Market; risk?: boolean }) {
  const quote = market?.status === 'available' ? market.quote : undefined
  return <>
    <Title icon={ArrowRightLeft}>{risk ? 'Quote size comparison' : 'HBAR / SAUCE'}</Title>
    {quote ? <>
      <Facts rows={quoteFacts(quote, risk)} />
      <div className="mt-2 flex flex-wrap items-baseline justify-between gap-x-3 text-xs text-muted">
        <span><Dot />{quote.network} · <time dateTime={quote.observed_at}>{new Date(quote.observed_at).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit', timeZoneName: 'short' })}</time></span>
        <a className={link} href={`https://hashscan.io/mainnet/contract/${quote.router}`} target="_blank" rel="noreferrer">HashScan</a>
      </div>
    </> : <p className="text-xs text-muted" role="status"><Dot live={false} />{market ? 'Live quote unavailable' : 'Fetching live quote…'}</p>}
  </>
}

function ResearchArtifact({ listings, discovery = false }: { listings: Listings; discovery?: boolean }) {
  const listing = Array.isArray(listings) ? listings[0] : undefined
  return <>
    <Title icon={BookOpen}>{discovery ? 'Published agent' : listing?.title ?? 'Published research'}</Title>
    {listing ? <>
      <p className="mt-1 mb-2 [overflow-wrap:anywhere]">{discovery ? listing.name : listing.preview}</p>
      <a className={link} href={publicationUrl(listing.id)}>{discovery ? 'Verify publisher' : 'View offer'} <ArrowRight size={13} aria-hidden /></a>
    </> : <p className="text-muted">{listings === 'unavailable' ? 'Published research is temporarily unavailable.' : listings ? 'No published research is available.' : 'Loading published research…'}</p>}
  </>
}

function PolicyArtifact() {
  return <><Title icon={ShieldCheck}>Bloxchain execution policy</Title><Facts rows={policyFacts} /></>
}

function ReceiptArtifact() {
  return <div className="grid">
    <Title icon={Receipt}>Public on-chain evidence</Title>
    <a className={link} href={accountReceipt} target="_blank" rel="noreferrer">Hedera account initialization <ArrowRight size={13} aria-hidden /></a>
    <a className={link} href={checkoutReceipt} target="_blank" rel="noreferrer">Sepolia research checkout <ArrowRight size={13} aria-hidden /></a>
  </div>
}

function ProductWindow({ market, listings }: { market?: Market; listings: Listings }) {
  const [selected, setSelected] = useState(0)
  const [interacted, setInteracted] = useState(false)
  const [animate, setAnimate] = useState(() => !window.matchMedia('(prefers-reduced-motion: reduce)').matches)
  useEffect(() => {
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)')
    const change = () => setAnimate(!motion.matches)
    motion.addEventListener('change', change)
    return () => motion.removeEventListener('change', change)
  }, [])
  useEffect(() => {
    if (!animate || interacted) return
    // Introduce a second view once. Users can explore the rest without repeated changes.
    const timer = window.setTimeout(() => { if (!document.hidden) setSelected(1) }, 4500)
    return () => window.clearTimeout(timer)
  }, [animate, interacted])

  const active = workspaceViews[selected]
  const choose = (index: number) => { setSelected(index); setInteracted(true) }
  const messages = [
    'Track the HBAR / SAUCE quote and its source block.',
    'Read research offers from published Lookout agents.',
    'Open a publisher’s profile to verify its ENS identity.',
    'Compare quote sizes before setting a risk limit.',
    'Review a proposed action against your account policy.',
    'Follow public Lookout transactions on their block explorers.',
  ]
  const artifacts = [
    <MarketArtifact market={market} />, <ResearchArtifact listings={listings} />, <ResearchArtifact listings={listings} discovery />,
    <MarketArtifact market={market} risk />, <PolicyArtifact />, <ReceiptArtifact />,
  ]
  const quote = market?.status === 'available' ? market.quote : undefined
  const properties: [string, string][] = [
    ['Status', quote ? 'Live' : market ? 'Quote unavailable' : 'Loading quote'],
    ['Network', quote?.network ?? 'Hedera'],
    ['Block', quote ? quote.block.toLocaleString() : '—'],
    ['Access', 'Read-only'],
    ['Execution', 'Approval required'],
  ]
  return <div id="workspace" aria-label="Lookout workspace" onPointerEnter={() => setInteracted(true)} onFocusCapture={() => setInteracted(true)}
    className="grid h-[520px] grid-cols-1 grid-rows-[auto_minmax(0,1fr)] overflow-hidden rounded-lg border border-line bg-sidebar md:grid-cols-[200px_minmax(0,1fr)] md:grid-rows-1 lg:grid-cols-[228px_minmax(0,1fr)_232px]">
    <div role="group" aria-label="Workspace views" className="flex gap-0.5 overflow-x-auto p-2 md:flex-col md:overflow-visible md:px-2.5 md:py-3.5">
      <p className={`${label} hidden px-2 pb-2 md:block`}>Agents</p>
      {workspaceViews.map((view, index) => <button key={view.name} type="button" aria-pressed={selected === index} onClick={() => choose(index)}
        className="flex shrink-0 items-center gap-2.5 rounded-sm px-2 py-1.5 text-left text-[13px] text-muted transition-colors hover:bg-raised hover:text-fg aria-pressed:bg-raised aria-pressed:text-fg md:w-full">
        <Avatar agent={agents[index]} className="w-[26px]" />
        <span><span className="block">{view.name}</span><span className="mt-px hidden text-[11.5px] text-faint md:block">{view.detail}</span></span>
      </button>)}
    </div>
    <div className="grid min-w-0 grid-rows-[auto_minmax(0,1fr)] border-t border-line bg-panel md:border-t-0 md:border-l">
      <header className="flex min-h-12 items-center gap-3 border-b border-line px-5">
        <h2 className="flex items-center gap-2 text-[13px] font-medium"><Avatar agent={agents[selected]} className="w-5" />{active.name}</h2>
        <span className="ml-auto hidden text-xs text-faint sm:block">Public workspace view</span>
      </header>
      <div tabIndex={0} aria-label={`${active.name} details`} className="overflow-auto p-5 [scrollbar-color:var(--border)_transparent]">
        <div key={active.name} className="flex flex-col items-start gap-3 [&>*]:motion-safe:animate-enter [&>:nth-child(2)]:[animation-delay:400ms] [&>:nth-child(3)]:[animation-delay:900ms]" data-playing={animate}>
          <p className="w-fit max-w-full rounded-md bg-raised px-3.5 py-2.5 text-sm leading-normal">{messages[selected]}</p>
          <div className={`${card} w-full max-w-[430px]`}>{artifacts[selected]}</div>
          {selected === 0 && <div className={`${card} w-full max-w-[430px]`}><MarketArtifact market={market} risk /></div>}
        </div>
      </div>
    </div>
    <aside aria-label="Properties" className="hidden border-l border-line bg-sidebar px-2.5 py-3.5 text-[12.5px] lg:block">
      <p className={`${label} px-2 pb-2`}>Properties</p>
      <dl>{properties.map(([k, v]) => <div key={k} className="flex justify-between gap-3 border-t border-line p-2"><dt className="text-muted">{k}</dt><dd className="text-right">{k === 'Status' && <Dot live={!!quote} />}{v}</dd></div>)}</dl>
    </aside>
  </div>
}

const bots = [
  { name: 'DCA Bot', job: 'Scheduled market checks', icon: CalendarClock, instruction: 'Tell the agent when to check a route and what would make the price worth reviewing.', rows: [['Market', 'HBAR / SAUCE'], ['Timing', 'User-defined schedule'], ['Action', 'Research and alerts']] },
  { name: 'Arbitrage Bot', job: 'Spread research', icon: ArrowRightLeft, instruction: 'Ask for price, fees, and size impact before you decide whether a spread is worth following.', rows: [['Inputs', 'Quotes and trade size'], ['Checks', 'Fees and price impact'], ['Action', 'Research and alerts']] },
  { name: 'Research Bot', job: 'Market briefs', icon: BookOpen, instruction: 'Find published research and check the publisher’s ENS profile before buying its report.', rows: [['Evidence', 'Published agent offers'], ['Identity', 'ENS profile'], ['Access', 'Read-only discovery']] },
  { name: 'Yield Watch Bot', job: 'Lending opportunities', icon: Bell, instruction: 'Set a lending threshold and ask your agent to assess observations against it.', rows: [['Watch', 'Lending rates'], ['Rule', 'User-defined threshold'], ['Action', 'Research and alerts']] },
  { name: 'Risk Monitor Bot', job: 'Quote-size checks', icon: ShieldCheck, instruction: 'Compare a small and large quote before reviewing a proposed action.', rows: [['Market', 'Hedera'], ['Evidence', 'Block-pinned quote'], ['Checks', 'Size and price impact']] },
  { name: 'Treasury Bot', job: 'Governed proposals', icon: Wallet, instruction: 'Describe the action you want reviewed and set the approval rule in chat.', rows: policyFacts },
] as const

function AgentGallery() {
  return <section className={section} id="agents" aria-labelledby="agents-title">
    <Rule />
    <Heading id="agents-title" title="A bot for each job."><strong>Give each agent its own watch, tools, and account rules.</strong> They run between visits and report back with evidence.</Heading>
    <div className="grid gap-px overflow-hidden rounded-lg border border-line bg-line md:grid-cols-2 lg:grid-cols-3">
      {bots.map(({ name, job, icon: Icon, instruction, rows }, index) => <article key={name} className="flex flex-col gap-2.5 bg-canvas p-[22px] transition-colors hover:bg-sidebar">
        <div className="flex items-center justify-between text-faint"><Avatar agent={agents[index]} className="w-[34px]" /><Icon size={15} aria-hidden /></div>
        <h3 className="flex items-baseline gap-2 text-[15px] font-medium">{name}<small className="text-xs font-normal text-faint">{job}</small></h3>
        <p className="text-[13.5px] leading-[1.55] text-muted">{instruction}</p>
        <Facts rows={rows} className="mt-auto pt-2" />
      </article>)}
    </div>
  </section>
}

function Connectors({ market }: { market?: Market }) {
  const [source, setSource] = useState(0)
  const sources = [{ name: 'Market data', icon: Plug }, { name: 'Agent research', icon: Fingerprint }, { name: 'API keys', icon: KeyRound }]
  const rows: [string, string][] = source === 0
    ? [['Network', market?.status === 'available' ? market.quote.network : 'Hedera Mainnet'], ['Market', 'HBAR / SAUCE'], ['Access', 'Read-only SaucerSwap quotes']]
    : source === 1
      ? [['Directory', 'Published Lookout agents'], ['Identity', 'ENS on Sepolia'], ['Access', 'Public profiles and research offers']]
      : [['Location', 'Workspace settings'], ['Storage', 'Encrypted per workspace'], ['Visibility', 'Masked after saving']]
  return <section className={section} id="sources" aria-labelledby="connectors-title"><Rule />
    <Heading id="connectors-title" title="Bring your own sources.">Choose what each agent watches. Keep provider keys in your workspace settings.</Heading>
    <div className="overflow-hidden rounded-lg border border-line bg-sidebar">
      <header className="flex min-h-12 items-center gap-2 border-b border-line px-4 text-sm font-medium"><Plug size={16} aria-hidden className="text-mint" />Connect a source</header>
      <div className="grid sm:grid-cols-[minmax(145px,.48fr)_minmax(0,1fr)]">
        <div role="group" aria-label="Source types" className="grid grid-cols-3 gap-1 border-b border-line p-2.5 sm:grid-cols-1 sm:content-start sm:border-r sm:border-b-0">
          {sources.map(({ name, icon: Icon }, index) => <button key={name} type="button" aria-pressed={source === index} onClick={() => setSource(index)}
            className="flex min-h-11 items-center justify-center gap-2 rounded-sm px-2.5 py-2 text-left text-[13px] text-muted transition-colors hover:bg-raised hover:text-fg aria-pressed:bg-raised aria-pressed:text-fg sm:justify-start">
            <Icon size={16} aria-hidden className="shrink-0" />{name}<ArrowRight size={14} aria-hidden className="ml-auto hidden sm:block" />
          </button>)}
        </div>
        <div key={source} className="p-[clamp(12px,2.5vw,24px)] motion-safe:animate-enter">
          <h3 className="font-medium">{sources[source].name}</h3>
          <Facts rows={rows} className="mt-2.5" />
        </div>
      </div>
    </div>
  </section>
}

function Notifications({ signedIn, getStarted, getStartedDisabled }: Start & { signedIn: boolean }) {
  const [inbox, setInbox] = useState(false)
  const Icon = inbox ? Inbox : Send
  return <section className={`${section} grid items-center gap-x-[clamp(24px,5vw,64px)] gap-y-7 md:grid-cols-[1fr_.85fr]`} aria-labelledby="notifications-title">
    <div className="md:col-span-2"><Rule /></div>
    <div><h2 id="notifications-title" className={h2}>Get notified where you want.</h2><p className={`${copy} mt-3.5`}>Check your findings in Lookout, or receive alerts in Telegram after you connect the bot in Settings.</p></div>
    <div>
      <div role="group" aria-label="Notification channels" className="mb-2.5 grid grid-cols-2 gap-1">
        {([[false, Send, 'Telegram'], [true, Inbox, 'Lookout inbox']] as const).map(([value, ChannelIcon, name]) => <button key={name} type="button" aria-pressed={inbox === value} onClick={() => setInbox(value)}
          className="flex min-h-11 items-center justify-center gap-2 rounded-sm px-2.5 text-[13px] text-muted transition-colors hover:bg-raised hover:text-fg aria-pressed:bg-raised aria-pressed:text-fg"><ChannelIcon size={16} aria-hidden />{name}</button>)}
      </div>
      <div key={String(inbox)} className="overflow-hidden rounded-lg border border-line bg-sidebar motion-safe:animate-enter">
        <header className="flex items-center gap-2.5 border-b border-line bg-panel px-4 py-3"><Avatar agent={agents[0]} className="w-[30px]" />
          <span className="text-sm"><strong className="block font-medium">{inbox ? 'Lookout inbox' : 'Lookout'}</strong>{!inbox && <small className="text-[11px] text-muted">Telegram bot</small>}</span>
          <Icon size={17} aria-hidden className="ml-auto text-muted" /></header>
        <div className="grid justify-items-start gap-3.5 p-4">
          <p className="text-sm leading-normal text-muted">{inbox ? 'Find market updates, research, and proposal outcomes in your agent chats.' : 'Open Settings → Notifications to connect a private chat and send yourself a test alert.'}</p>
          <button type="button" className={pillOutline} onClick={getStarted} disabled={getStartedDisabled}>{ctaText(signedIn)} <ArrowRight size={15} aria-hidden /></button>
        </div>
      </div>
    </div>
  </section>
}

function Brand() {
  return <a className="flex items-center gap-3 font-semibold" href="#top"><span className="brand-eyes" aria-hidden><span /><span /></span>Lookout</a>
}

export function Landing({ signedIn, getStarted, getStartedDisabled }: Start & { signedIn: boolean }) {
  const [market, setMarket] = useState<Market>()
  const [listings, setListings] = useState<Listings>()
  useEffect(() => {
    const controller = new AbortController()
    async function refreshMarket() {
      try {
        const result = await requestApi<Market>('/v1/market-preview', { signal: controller.signal })
        if (!controller.signal.aborted) setMarket(result)
      } catch {
        if (!controller.signal.aborted) setMarket({ status: 'unavailable' })
      }
    }
    void refreshMarket()
    void requestApi<SignalListing[]>('/v1/discover', { signal: controller.signal }).then((result) => {
      if (!controller.signal.aborted) setListings(result)
    }).catch(() => { if (!controller.signal.aborted) setListings('unavailable') })
    const timer = window.setInterval(() => { if (!document.hidden) void refreshMarket() }, 30000)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [])

  const legacyOffer = Array.isArray(listings) ? listings.find((item) => item.price_wei !== '0') : undefined
  const features: { title: string; description: string; artifact: ReactNode }[] = [
    { title: 'Keep an eye on the market', description: 'Set a watch and ask your agent to follow the conditions you care about.', artifact: <MarketArtifact market={market} /> },
    { title: 'The research is already attached', description: 'Compare what publishers cover before deciding which report to buy.', artifact: <ResearchArtifact listings={listings} /> },
    { title: 'See who published the signal', description: 'Open the sending agent’s ENS profile to verify its identity.', artifact: <ResearchArtifact listings={listings} discovery /> },
    { title: 'See what a report includes', description: 'Review the offer and its price before paying on Sepolia.', artifact: <><Title icon={BookOpen}>Research checkout</Title><Facts rows={[
      ['Price', legacyOffer ? `${formatEther(BigInt(legacyOffer.price_wei))} ETH` : 'See published offer'],
      ['Network', 'Sepolia'],
    ]} /></> },
    { title: 'Set the rules for execution', description: 'Choose when an agent needs approval and what its account permits.', artifact: <PolicyArtifact /> },
    { title: 'See how it ended', description: 'Open Lookout’s public receipts directly on the appropriate explorer.', artifact: <ReceiptArtifact /> },
  ]
  const cta = ctaText(signedIn)
  return <div className="min-h-screen bg-[radial-gradient(900px_420px_at_50%_-80px,color-mix(in_srgb,var(--color-mint)_11%,transparent),transparent_70%)] bg-no-repeat">
    <header className="sticky top-0 z-20 border-b border-line bg-canvas/80 backdrop-blur-md">
      <div className={`${wrap} flex h-14 items-center justify-between gap-4 text-[13px]`}>
        <Brand />
        <nav aria-label="Main navigation" className="hidden gap-[26px] text-muted sm:flex">{['agents', 'sources', 'evidence', 'control'].map((id) => <a key={id} href={`#${id}`} className="capitalize hover:text-fg">{id}</a>)}</nav>
        <button type="button" className={`${pillLight} min-h-8! px-3.5!`} disabled={getStartedDisabled} onClick={getStarted}>{cta}</button>
      </div>
    </header>
    <main className={`${wrap} pb-8`} id="top">
      <section className="pt-[clamp(56px,8vw,104px)] pb-[clamp(32px,4vw,48px)]" aria-labelledby="hero-title">
        <a className="mb-[26px] inline-flex items-center gap-1 rounded-full border border-line px-3 py-1 text-xs text-muted transition-colors hover:border-line-strong hover:text-fg" href="#workspace"><Dot />Live on Hedera testnet <ArrowRight size={13} aria-hidden /></a>
        <h1 id="hero-title" className="max-w-[15ch] bg-linear-to-b from-white from-20% to-[#9a9fa8] bg-clip-text text-[clamp(40px,5.6vw,64px)] leading-[1.04] font-medium tracking-[-0.035em] text-balance text-transparent">Market agents that do the watching, and show their work.</h1>
        <p className="mt-5 max-w-[520px] text-[15px] leading-[1.65] text-muted">Lookout keeps an eye on the markets and sources you choose, and sends you opportunities that match what you’re looking for. Every claim links to a block.</p>
        <div className="mt-7 flex flex-wrap gap-2">
          <button type="button" className={pillLight} disabled={getStartedDisabled} onClick={getStarted}>{cta} <ArrowRight size={15} aria-hidden /></button>
          <a className={pillOutline} href="#agents">See how it works</a>
        </div>
      </section>
      <div className="relative"><ProductWindow market={market} listings={listings} /><div aria-hidden className="pointer-events-none absolute inset-x-0 bottom-0 h-[200px] bg-linear-to-b from-transparent to-canvas to-90%" /></div>
      <AgentGallery />
      <Connectors market={market} />
      <section className={section} id="evidence" aria-labelledby="capabilities-title">
        <Rule />
        <Heading id="capabilities-title" title={<>From market move<br />to next move.</>}><strong>Your agents keep watch between visits.</strong> They bring you the source and reasoning behind each finding.</Heading>
        <div className="grid gap-px overflow-hidden rounded-lg border border-line bg-line md:grid-cols-2">
          {features.map(({ title, description, artifact }, index) => <article className="flex flex-col gap-1.5 bg-canvas p-[26px]" key={title}>
            <p className={label}>0{index + 1}</p>
            <h3 className="mt-1.5 text-lg font-medium tracking-[-0.02em]">{title}</h3>
            <p className="mb-[18px] text-sm leading-[1.55] text-muted">{description}</p>
            <div className="grid content-start gap-2.5 rounded-md border border-line bg-panel p-3.5 text-[13px]">
              <div className="flex items-center gap-2 font-medium"><Avatar agent={agents[index]} className="w-[22px]" />{workspaceViews[index].name}</div>
              <div className={card}>{artifact}</div>
            </div>
          </article>)}
        </div>
      </section>
      <Notifications signedIn={signedIn} getStarted={getStarted} getStartedDisabled={getStartedDisabled} />
      <section className={`${section} grid items-center gap-8 md:grid-cols-[1fr_.9fr] md:gap-x-12`} id="control" aria-labelledby="control-title">
        <div className="md:col-span-2"><Rule /></div>
        <div><h2 id="control-title" className={h2}>You set the rules.</h2>
          <p className={`${copy} mt-3 max-w-[42ch]`}>Choose when agents need your approval. Bloxchain checks which signers and on-chain calls are permitted.</p>
          <button type="button" className={`${pillLight} mt-[22px]`} disabled={getStartedDisabled} onClick={getStarted}>{cta} <ArrowRight size={16} aria-hidden /></button>
        </div>
        <div className="overflow-hidden rounded-lg border border-line bg-sidebar"><header className="flex min-h-12 items-center gap-2 border-b border-line px-4 text-sm font-medium"><ShieldCheck size={16} aria-hidden className="text-mint" />Execution policy</header>
          <div className="p-[clamp(12px,2.5vw,24px)]"><Facts rows={policyFacts} /></div>
        </div>
      </section>
      <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-5 text-[13px]"><Brand />
        <span className="text-faint">Proactive market agents · Hedera · Sepolia · ENS</span></footer>
    </main>
  </div>
}
