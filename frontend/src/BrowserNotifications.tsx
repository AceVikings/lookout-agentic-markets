import { useEffect, useState } from 'react'
import type { Api } from './signal-types'
import { errorText, hint, pillOutline } from './ui'

const changeEvent = 'lookout-browser-notifications'
const enabledKey = (owner: string) => `lookout:notifications:on:${owner.toLowerCase()}`
const cursorKey = (owner: string) => `lookout:notifications:seen:${owner.toLowerCase()}`
const supported = () => typeof Notification !== 'undefined'
const active = (owner: string) => supported() && Notification.permission === 'granted' && localStorage.getItem(enabledKey(owner)) === 'yes'
const bodies = {
  result: 'Your agent posted a result.',
  access: 'Your agent is requesting access.',
  information: 'Your agent has a question for you.',
  agent_call_offer: 'Your agent found a paid answer.',
  hedera_proposal: 'Your agent proposed an on-chain action.',
}
type BrowserNotice = { id: string; agentId: string; name: string; createdAt: string; kind: keyof typeof bodies }

export function useBrowserNotifications(api: Api, owner?: string) {
  useEffect(() => {
    if (!owner || !supported()) return
    let running = false
    const controller = new AbortController()
    async function refresh(address: string) {
      if (running || !active(address)) return
      running = true
      try {
        const notices = await api<BrowserNotice[]>('/v1/notifications/browser', { signal: controller.signal })
        if (controller.signal.aborted || !active(address)) return
        const previous = localStorage.getItem(cursorKey(address))
        const newest = notices[0]
        if (!newest) return
        const index = notices.findIndex(({ id }) => id === previous)
        const fresh = previous ? notices.slice(0, index < 0 ? 3 : index) : []
        localStorage.setItem(cursorKey(address), newest.id)
        for (const item of fresh.slice(0, 3).reverse()) {
          const notification = new Notification(item.name, { body: bodies[item.kind], tag: item.id })
          notification.onclick = () => {
            window.focus()
            window.location.assign(`/app?agent=${encodeURIComponent(item.agentId)}`)
            notification.close()
          }
        }
      } catch { /* A transient error leaves polling available on the next tick. */ }
      finally { running = false }
    }
    const update = () => void refresh(owner)
    update()
    const timer = window.setInterval(update, 25_000)
    window.addEventListener(changeEvent, update)
    return () => { window.clearInterval(timer); window.removeEventListener(changeEvent, update); controller.abort() }
  }, [api, owner])
}

export function BrowserNotifications({ owner }: { owner?: string }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [enabled, setEnabled] = useState(() => !!owner && active(owner))
  if (!owner || !supported()) return null
  const address = owner

  async function toggle() {
    setError('')
    setBusy(true)
    try {
      if (enabled) {
        localStorage.removeItem(enabledKey(address))
        setEnabled(false)
        return
      }
      if (await Notification.requestPermission() !== 'granted') throw new Error('Allow notifications for Lookout in your browser settings.')
      localStorage.removeItem(cursorKey(address))
      localStorage.setItem(enabledKey(address), 'yes')
      setEnabled(true)
      window.dispatchEvent(new Event(changeEvent))
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Browser notifications could not be enabled.')
    } finally {
      setBusy(false)
    }
  }

  return <section className="flex flex-col gap-3" aria-label="Browser notifications">
    <h2>Browser notifications</h2>
    <p className={hint}>Get agent alerts while Lookout is open in this browser. Notifications show the agent’s name and alert type.</p>
    {error && <p className={errorText} role="alert">{error}</p>}
    <button className={`${pillOutline} self-start`} type="button" disabled={busy}
      onClick={() => void toggle()}>{enabled ? 'Turn off browser notifications' : 'Enable browser notifications'}</button>
  </section>
}
