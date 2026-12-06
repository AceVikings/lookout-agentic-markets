// Shared Tailwind class recipes. Tokens live in @theme (styles.css); rules in ../DESIGN.md.
const pillBase = 'inline-flex items-center justify-center gap-2 rounded-full border border-transparent font-medium whitespace-nowrap transition-colors disabled:cursor-default disabled:opacity-55'
const pillSize = 'min-h-10 px-4 py-2 text-sm'
const pillSizeSm = 'min-h-9 px-3.5 py-1.5 text-[13px]'
const light = 'bg-fg text-canvas hover:bg-white'
const outline = 'border-line-strong hover:border-faint hover:bg-raised'

export const pill = `${pillBase} ${pillSize}`
export const pillLight = `${pillBase} ${pillSize} ${light}`
export const pillOutline = `${pillBase} ${pillSize} ${outline}`
export const pillLightSm = `${pillBase} ${pillSizeSm} ${light}`
export const pillOutlineSm = `${pillBase} ${pillSizeSm} ${outline}`

export const iconButton = 'inline-flex size-10 shrink-0 items-center justify-center rounded-full border border-line transition-colors hover:border-line-strong hover:bg-raised disabled:cursor-default disabled:opacity-55'
export const iconGhost = 'inline-flex size-10 shrink-0 items-center justify-center rounded-full text-muted transition-colors hover:bg-raised hover:text-fg aria-expanded:bg-raised aria-pressed:text-fg disabled:cursor-default disabled:opacity-55'

export const link = 'inline-flex w-fit items-center gap-1.5 py-1 text-[13px] text-mint underline-offset-4 [overflow-wrap:anywhere] hover:underline'
export const card = 'rounded-md border border-line bg-sidebar p-3.5 text-[13px]'
export const label = 'text-[11px] uppercase tracking-[.08em] text-faint'
export const hint = 'text-[13px] text-muted'
export const errorText = 'py-2 text-[13px] text-[#f2a4a4]'

export const bubble = 'w-fit max-w-full text-sm leading-[1.7] whitespace-pre-wrap [overflow-wrap:anywhere]'
export const bubbleOut = 'w-fit max-w-[min(85%,520px)] rounded-lg border border-line bg-raised px-3.5 py-2 text-sm leading-[1.7] whitespace-pre-wrap text-fg [overflow-wrap:anywhere]'

export const wrap = 'mx-auto w-[calc(100%-32px)] max-w-[1136px] sm:w-[calc(100%-48px)]'
export const section = 'my-[clamp(80px,11vw,140px)]'
export const h2 = 'text-[clamp(28px,3.6vw,40px)] leading-[1.1] font-medium tracking-[-0.03em]'
export const copy = 'text-sm leading-relaxed text-muted'

export const composerBar = 'mx-auto mb-[max(12px,env(safe-area-inset-bottom))] flex w-[min(100%,720px)] shrink-0 items-center gap-1.5 rounded-lg border border-line bg-sidebar py-1.5 pr-1.5 pl-3 transition-colors focus-within:border-line-strong'
export const composerInput = 'field-sizing-content max-h-[152px] min-h-10 min-w-0 flex-1 resize-none rounded-sm bg-transparent px-1 py-2 text-sm leading-[22px] placeholder:text-muted'
export const sendButton = 'inline-flex size-8 shrink-0 items-center justify-center rounded-full bg-fg text-canvas transition-colors hover:bg-white disabled:cursor-default disabled:bg-raised disabled:text-faint disabled:opacity-100'
export const railRow = 'flex min-h-[34px] w-full items-center gap-2.5 rounded-sm px-2 py-1 text-left text-muted transition-colors hover:bg-raised hover:text-fg aria-pressed:bg-raised aria-pressed:text-fg max-md:w-auto max-md:max-w-[165px] max-md:shrink-0'
export const railIcon = 'inline-flex h-11 w-10 shrink-0 items-center justify-center text-muted transition-colors hover:text-fg aria-pressed:text-fg'
export const chatAvatar = 'mt-px w-[22px]'

export const updateCard = 'mb-3.5 grid w-full max-w-[580px] gap-2.5 rounded-md border border-line bg-sidebar p-3.5 text-fg [overflow-wrap:anywhere]'
export const updateTitle = 'flex flex-wrap items-center gap-[7px] text-[13px] text-mint'
export const updateState = 'ml-auto text-xs text-muted'
export const updateReply = 'rounded-md bg-raised px-2.5 py-2 text-[13px] whitespace-pre-wrap'
export const cardHeading = 'text-[15px] font-medium'
export const cardText = 'text-sm whitespace-pre-wrap'
export const actions = 'flex flex-wrap items-center gap-2.5'
export const mono = 'font-mono [overflow-wrap:anywhere]'
export const tag = 'inline-block rounded-full border border-line px-2 py-1 text-[11px] text-mint'
export const field = 'w-full min-w-0 rounded-sm border border-line bg-sidebar px-3 py-2 text-fg placeholder:text-muted focus:border-line-strong'
export const ghostAction = 'inline-flex min-h-11 items-center gap-[7px] rounded-md px-2.5 py-1.5 text-[13px] font-medium text-muted transition-colors hover:bg-raised hover:text-fg focus-visible:bg-raised focus-visible:text-fg [&_svg]:shrink-0'
export const hideMarker = '[&::-webkit-details-marker]:hidden'
export const turn = 'mb-[22px] grid gap-2.5'
export const reply = 'flex items-start gap-3'
export const setupOptions = 'mb-2 ml-[35px] flex flex-wrap gap-[7px]'
export const sectionHeading = 'mb-4 flex flex-wrap items-center justify-between gap-2.5'

export const dialogBox = 'm-auto max-h-[calc(100dvh-28px)] w-[min(calc(100%-32px),420px)] overflow-auto rounded-lg border border-line bg-panel p-6 text-fg backdrop:bg-black/65'
export const dialogForm = 'grid gap-3.5 [&_label]:grid [&_label]:gap-1.5'
export const recordSummary = 'grid min-h-12 cursor-pointer grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-2.5 px-3 py-2 text-sm hover:bg-sidebar [&::-webkit-details-marker]:hidden [&>svg:first-child]:text-mint [&>svg]:flex-none'
export const recordBody = 'grid gap-2 pr-3 pb-3.5 pl-[39px] text-[13px] text-muted [overflow-wrap:anywhere] [&_svg]:text-mint [&_code]:text-fg'
export const chevron = 'transition-transform group-open:rotate-180'
export const inlineLink = 'flex min-h-10 w-fit items-center gap-2 text-sm text-mint underline-offset-4 hover:underline'

export const appPanel = 'flex min-w-0 flex-col gap-4 rounded-md border border-line bg-sidebar p-4 [&_p]:text-[13px] [&_p]:text-muted [&_p]:[overflow-wrap:anywhere] [&_h3]:text-[15px] [&_h3]:font-medium'
export const tab = 'min-h-11 shrink-0 rounded-md px-2.5 py-1.5 text-[13px] font-medium whitespace-nowrap text-muted transition-colors hover:bg-raised hover:text-fg focus-visible:bg-raised focus-visible:text-fg aria-pressed:bg-raised aria-pressed:text-fg'
export const settingsH2 = 'text-[17px] font-medium tracking-[-0.015em]'
export const memoryCard = 'mb-2 flex items-start justify-between gap-3 rounded-md border border-line bg-sidebar p-3 text-sm [&_h3]:mb-1 [&_h3]:font-medium [&_p]:min-w-0 [&_p]:whitespace-pre-wrap [&_p]:[overflow-wrap:anywhere]'
export const emptyState = 'grid gap-1.5 rounded-md border border-dashed border-line p-5 text-sm [&_svg]:text-muted [&_h3]:font-medium [&_p]:text-muted'
export const factsDl = 'grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-[13px] [&_dt]:text-muted [&_dd]:[overflow-wrap:anywhere]'
export const policyRow = 'grid grid-cols-[20px_minmax(0,1fr)_auto] items-start gap-3 p-3.5 not-first:border-t not-first:border-line max-[540px]:grid-cols-[20px_minmax(0,1fr)] max-[540px]:gap-x-2.5 max-[540px]:gap-y-[7px]'
export const policyDetail = 'grid min-w-0 gap-1 text-sm [&_h3]:font-medium [&_p]:text-[13px] [&_p]:text-muted [&_dt]:text-[13px] [&_dt]:text-muted [&_dl]:mt-[5px] [&_dl]:grid [&_dl]:grid-cols-[auto_minmax(0,1fr)] [&_dl]:gap-x-[15px] [&_dl]:gap-y-1.5 [&_dl]:text-[13px] [&_dd]:[overflow-wrap:anywhere]'
