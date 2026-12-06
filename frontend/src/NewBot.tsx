import { useRef, useState, type FormEvent } from 'react'
import { Avatar, agents, avatarColors, type AgentAppearance } from './Agents'
import { errorText, field, ghostAction, hint, pillLight, pillOutline } from './ui'

const shapes = [
  { shape: agents[0].shape, label: 'Wide eyes' },
  { shape: agents[1].shape, label: 'Tall eyes' },
  { shape: agents[2].shape, label: 'Tilted eyes' },
  { shape: agents[3].shape, label: 'Side-eye' },
  { shape: agents[4].shape, label: 'Curious eyes' },
  { shape: agents[5].shape, label: 'Uneven eyes' },
]

export type NewBotDetails = { name: string; appearance: AgentAppearance; requestKey: string }

export function NewBot({ create, createMarketTeam, back }: {
  create: (details: NewBotDetails) => Promise<void>; createMarketTeam: () => Promise<void>; back?: () => void
}) {
  const [name, setName] = useState('')
  const [appearance, setAppearance] = useState<AgentAppearance>({ shape: 'watch', color: 'mint' })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const pending = useRef(false)
  const previousRequest = useRef<{ value: string; key: string } | null>(null)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending.current || !name.trim()) return
    const details = { name: name.trim(), appearance }
    const value = JSON.stringify(details)
    if (previousRequest.current?.value !== value) previousRequest.current = { value, key: crypto.randomUUID() }
    pending.current = true
    setBusy(true)
    setError('')
    try {
      await create({ ...details, requestKey: previousRequest.current.key })
    } catch (error) {
      setError(error instanceof Error ? error.message : 'Couldn’t create the bot. Try again.')
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  async function setUpTeam() {
    if (pending.current) return
    pending.current = true
    setBusy(true)
    setError('')
    try {
      await createMarketTeam()
    } catch (error) {
      setError(error instanceof Error ? error.message : 'Couldn’t set up the Hedera team. Try again.')
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  return <section className="grid min-h-full min-w-0 grid-rows-[auto_1fr]" aria-labelledby="new-bot-title">
    <header className="flex min-h-[60px] items-center justify-between gap-3 border-b border-line px-[clamp(16px,3vw,32px)] py-2">
      <div className="flex items-center gap-2"><Avatar agent={appearance} className="w-6" /><h1 id="new-bot-title" className="text-[15px] font-medium">New bot</h1></div>
      {back && <button className={pillOutline} type="button" onClick={back} disabled={busy}>Back to agents</button>}
    </header>

    <form className="mx-auto my-[clamp(28px,6vh,64px)] grid w-[min(100%-32px,336px)] justify-items-center gap-2 self-center" onSubmit={submit} aria-busy={busy}>
      <div className="mb-2 grid size-24 place-items-center"><Avatar agent={appearance} className="w-[88px]" /></div>
      <fieldset className="grid w-[min(100%,284px)] grid-cols-[repeat(6,minmax(0,44px))] gap-1 disabled:opacity-60" disabled={busy}>
        <legend className="sr-only">Bot color</legend>
        {avatarColors.map((color) => <label key={color} title={color} className="relative grid cursor-pointer place-items-center">
          <input className="peer sr-only" type="radio" name="bot-color" value={color} checked={appearance.color === color}
            onChange={() => setAppearance({ ...appearance, color })} />
          <span className="grid h-11 w-full place-items-center rounded-md border border-transparent before:size-[19px] before:rounded-full before:bg-(--eye) before:content-[''] hover:bg-raised peer-checked:border-muted peer-checked:bg-raised peer-focus-visible:bg-raised" data-color={color} aria-hidden="true" />
          <span className="sr-only">{color}</span>
        </label>)}
      </fieldset>
      <fieldset className="grid w-[min(100%,284px)] grid-cols-[repeat(6,minmax(0,44px))] gap-1 disabled:opacity-60" disabled={busy}>
        <legend className="sr-only">Eye shape</legend>
        {shapes.map(({ shape, label }) => <label key={shape} title={label} className="relative grid cursor-pointer place-items-center">
          <input className="peer sr-only" type="radio" name="bot-shape" value={shape} checked={appearance.shape === shape}
            onChange={() => setAppearance({ ...appearance, shape })} />
          <span className="grid h-11 w-full place-items-center rounded-md border border-transparent hover:bg-raised peer-checked:border-muted peer-checked:bg-raised peer-focus-visible:bg-raised"><Avatar agent={{ shape, color: appearance.color }} className="w-7" /></span>
          <span className="sr-only">{label}</span>
        </label>)}
      </fieldset>
      <label className="mt-3 grid w-full gap-1.5 text-[13px] text-muted">Name
        <input className={`${field} min-h-11 text-base`} value={name} placeholder="New bot" required maxLength={80} autoComplete="off" disabled={busy}
          onChange={(event) => { setName(event.target.value); setError('') }} />
      </label>
      {error && <p className={errorText} role="alert">{error}</p>}
      <button className={pillLight} type="submit" disabled={busy || !name.trim()}>{busy ? 'Creating…' : 'Get started'}</button>
      <p className={`${hint} text-center`}>Your wallet confirms Hedera Testnet setup. New agents start private.</p>
      <button className={ghostAction} type="button" disabled={busy} onClick={() => void setUpTeam()}>
        Set up Hedera team
      </button>
    </form>

  </section>
}
