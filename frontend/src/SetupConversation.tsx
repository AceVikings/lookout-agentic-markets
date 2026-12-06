import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ArrowUp, Settings2 } from 'lucide-react'
import { Avatar, type AvatarStyle } from './Agents'
import { finished, setupIntent, type ChatStep, type SetupContext } from './setup-chat'
import { bubble, bubbleOut, chatAvatar, composerBar, composerInput, errorText, hideMarker, hint, pillLightSm, pillOutlineSm, reply, sectionHeading, sendButton, setupOptions, turn } from './ui'

type Entry = { text: string; createdAt: number; fromUser?: boolean; error?: boolean }
const entry = (text: string, options?: Pick<Entry, 'fromUser' | 'error'>): Entry => ({ text, createdAt: Date.now(), ...options })

export function useSetupConversation(context: SetupContext, initial?: ChatStep) {
  const [step, setStep] = useState<ChatStep | null>(initial ?? null)
  const [entries, setEntries] = useState<Entry[]>([])
  const [busy, setBusy] = useState(false)
  const pending = useRef(false)

  async function submit(answer: string, fallback?: () => Promise<void>, startNew = false) {
    if (pending.current) return
    if (/\b(?:sk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}|AKIA[A-Z0-9]{16}|gh[pousr]_[A-Za-z0-9]{20,})\b|-----BEGIN [A-Z ]*PRIVATE KEY-----/.test(answer)) {
      setEntries((all) => [...all, entry('Lookout provides model access. If this is a connector credential, save it in Settings.', { error: true })])
      return
    }
    pending.current = true
    setBusy(true)
    const reply = (text: string) => setEntries((all) => [...all, entry(text)])
    try {
      if (step && !startNew && /^(cancel|start over)$/i.test(answer)) {
        setEntries((all) => [...all, entry(step.prompt), entry(answer, { fromUser: true }), entry('Setup cancelled.')])
        setStep(initial ?? null)
        return
      }
      if (step && !startNew) {
        if (step.confirmation && !/^(confirm|yes|approve|continue)$/i.test(answer)) {
          throw new Error('Say “confirm” to continue or “cancel” to stop.')
        }
        setEntries((all) => [...all, entry(step.prompt), entry(answer, { fromUser: true })])
        const result = await step.accept(answer, reply)
        setStep(result === finished ? null : result)
        return
      }
      const next = await setupIntent(context, answer)
      if (next) {
        setEntries((all) => [...all, entry(answer, { fromUser: true })])
        setStep(next)
        return
      }
      if (fallback) await fallback()
      else reply('Try one of the prompts below to set up your Lookout account.')
    } catch (error) {
      setEntries((all) => [...all, entry(error instanceof Error ? error.message : 'Setup couldn’t finish. Try again.', { error: true })])
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  return { busy, step, entries, submit }
}

type Setup = ReturnType<typeof useSetupConversation>

export function ChatOpening({ text, avatar }: { text: string; avatar: AvatarStyle }) {
  return <div className={turn}>
    <div className={reply}><Avatar agent={avatar} className={chatAvatar} /><p className={bubble}>{text}</p></div>
  </div>
}

export function SetupMessage({ entry: { text, fromUser, error }, avatar }: { entry: Entry; avatar: AvatarStyle }) {
  return <div className={turn}>
    {fromUser ? <div className="flex justify-end"><p className={bubbleOut}>{text}</p></div>
      : <div className={reply}><Avatar agent={avatar} className={chatAvatar} /><p className={bubble} role={error ? 'alert' : undefined}>{text}</p></div>}
  </div>
}

export function SetupPrompt({ setup, avatar }: { setup: Setup; avatar: AvatarStyle }) {
  return <>
    {setup.step && <div className={turn}>
      <div className={reply}><Avatar agent={avatar} className={chatAvatar} /><p className={bubble}>{setup.step.prompt}</p></div>
      <div className={setupOptions}>
        {(setup.step.confirmation ? ['Confirm'] : setup.step.choices ?? []).map((choice) =>
          <button className={setup.step?.confirmation ? pillLightSm : pillOutlineSm} type="button" key={choice}
            disabled={setup.busy} onClick={() => void setup.submit(choice)}>{choice}</button>)}
        <button className={pillOutlineSm} type="button" disabled={setup.busy} onClick={() => void setup.submit('Cancel')}>Cancel</button>
      </div>
    </div>}
    {setup.busy && <p className={hint} role="status">Working on it…</p>}
  </>
}

export function SetupShortcuts({ prompts, busy, choose }: { prompts: string[]; busy: boolean; choose: (prompt: string) => void }) {
  return <details>
    <summary className={`flex w-fit cursor-pointer items-center gap-[7px] px-2.5 py-[7px] text-[13px] ${hideMarker}`}><Settings2 size={15} aria-hidden /> Set up in chat</summary>
    <div className="mt-1.5 mb-2 flex flex-wrap gap-[7px]">
      {prompts.map((prompt) => <button type="button" className={pillOutlineSm} key={prompt} disabled={busy} onClick={(event) => {
        event.currentTarget.closest('details')?.removeAttribute('open')
        choose(prompt)
      }}>{prompt}</button>)}
    </div>
  </details>
}

export function WorkspaceSetupChat({ avatar, context, title, initial, prompts, initialPrompt, loadError, close }: {
  avatar: AvatarStyle; context: SetupContext; title: string; initial?: ChatStep; prompts: string[]
  initialPrompt: string; loadError?: string; close?: () => void
}) {
  const setup = useSetupConversation(context, initial)
  const [draft, setDraft] = useState('')
  const log = useRef<HTMLDivElement>(null)
  const composer = useRef<HTMLTextAreaElement>(null)
  const form = useRef<HTMLFormElement>(null)
  useEffect(() => { composer.current?.focus() }, [])
  useEffect(() => { if (log.current) log.current.scrollTop = log.current.scrollHeight }, [setup.entries, setup.step])
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!draft.trim() || setup.busy) return
    void setup.submit(draft.trim())
    setDraft('')
  }
  return <section className="flex h-full min-h-0 min-w-0 flex-1 flex-col p-6" aria-label={title}>
    <header className={sectionHeading}><h1 className="text-2xl font-medium">{title}</h1>{close && <button type="button" className={pillOutlineSm} disabled={setup.busy} onClick={close}>Back to agents</button>}</header>
    <div ref={log} className="min-h-0 flex-1 overflow-auto py-6 [&>*]:mx-auto [&>*]:max-w-[720px]" role="log">
      <ChatOpening text={initialPrompt} avatar={avatar} />
      {loadError && <p className={errorText} role="alert">{loadError}</p>}
      {setup.entries.map((item, index) => <SetupMessage key={index} entry={item} avatar={avatar} />)}
      <SetupPrompt setup={setup} avatar={avatar} />
    </div>
    {!setup.step && prompts.length > 0 && <SetupShortcuts prompts={prompts} busy={setup.busy} choose={(prompt) => void setup.submit(prompt)} />}
    <form ref={form} className={composerBar} onSubmit={submit}>
      <label className="sr-only" htmlFor="workspace-setup-message">Message Lookout</label>
      <textarea id="workspace-setup-message" className={composerInput} ref={composer} rows={1} maxLength={4000} placeholder="Message Lookout…" value={draft}
        disabled={setup.busy} onChange={(event) => setDraft(event.target.value)} onKeyDown={(event) => {
          if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault()
            form.current?.requestSubmit()
          }
        }} />
      <button className={sendButton} type="submit" aria-label="Send message" disabled={setup.busy || !draft.trim()}><ArrowUp size={16} aria-hidden /></button>
    </form>
  </section>
}
