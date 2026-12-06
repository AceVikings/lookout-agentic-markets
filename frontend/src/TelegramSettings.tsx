import { useEffect, useState } from 'react'
import { ArrowUpRight } from 'lucide-react'
import { sealSecret } from './SecretSettings'
import type { Api } from './signal-types'
import { actions, errorText, hint, pillLight, pillOutline } from './ui'

type Status = { available: boolean; connected: boolean; can_configure: boolean; personal: boolean; username: string | null }
const endpoint = '/v1/notifications/telegram'
const botCredentialName = 'TelegramPersonalBotToken'

export function TelegramSettings({ api }: { api: Api }) {
  const [status, setStatus] = useState<Status>()
  const [link, setLink] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [testQueued, setTestQueued] = useState(false)
  const [botToken, setBotToken] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    async function refresh() {
      try {
        const latest = await api<Status>(endpoint, { signal: controller.signal })
        if (controller.signal.aborted) return
        setStatus(latest)
        if (latest.connected) setLink('')
      } catch {
        if (!controller.signal.aborted) setError('Couldn’t check the Telegram connection.')
      }
    }
    void refresh()
    const timer = link ? window.setInterval(() => void refresh(), 3000) : undefined
    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [api, link])

  async function change(mode: 'configure' | 'link' | 'disconnect' | 'test') {
    setBusy(true)
    setError('')
    try {
      if (mode === 'configure') {
        const envelope = await sealSecret(botCredentialName, botToken.trim())
        const { username } = await api<{ username: string }>(`${endpoint}/configure`, {
          method: 'POST', body: JSON.stringify({ name: botCredentialName, ...envelope }),
        })
        setBotToken('')
        setLink('')
        setStatus((current) => current && { ...current, available: true, connected: false, personal: true, username })
      } else if (mode === 'link') {
        const { url } = await api<{ url: string }>(`${endpoint}/link`, { method: 'POST' })
        setLink(url)
      } else if (mode === 'disconnect') {
        await api(`${endpoint}/disconnect`, { method: 'POST' })
        setStatus((current) => current && { ...current, connected: false })
        setTestQueued(false)
      } else {
        await api(`${endpoint}/test`, { method: 'POST' })
        setTestQueued(true)
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Couldn’t change the Telegram connection.')
    } finally {
      setBusy(false)
    }
  }

  return <section className="flex flex-col gap-4" aria-label="Telegram notifications">
    <h2 className="text-[17px] font-medium tracking-[-0.015em]">Telegram</h2>
    <p className={hint}>Get market updates, approval requests, and transaction results in your private Telegram chat.</p>
    {error && <p role="alert" className={errorText}>{error}</p>}
    {!status && !error && <p className={hint} role="status">Checking Telegram…</p>}
    {status?.can_configure && !status.personal && <form className="flex flex-col items-start gap-3" onSubmit={(event) => {
      event.preventDefault()
      void change('configure')
    }}>
      <p className={hint}>Open <a className="text-mint underline" href="https://t.me/BotFather" target="_blank" rel="noreferrer">BotFather</a>, send <code>/newbot</code>, and follow the prompts to create your own bot. Paste its token here to let Lookout deliver notifications.</p>
      <label className="flex w-full max-w-sm flex-col gap-1.5 text-[13px]">
        Bot token
        <input className="min-h-10 rounded-md border border-line bg-sidebar px-3 text-fg" type="password" value={botToken}
          onChange={(event) => setBotToken(event.target.value)} autoComplete="off" spellCheck={false} required />
      </label>
      <button className={pillLight} type="submit" disabled={busy || !botToken.trim()}>Save bot</button>
    </form>}
    {status && !status.available && !status.can_configure && <p className={hint}>Telegram setup is unavailable. Agent alerts still appear in Lookout.</p>}
    {status?.personal && status.username && <p className={hint}>Your bot <strong>@{status.username}</strong></p>}
    {status?.available && !status.connected && <ol>
      <li>Start the connection here and open your private bot chat in Telegram.</li>
      <li>Sign in to Telegram if prompted, then select <strong>Start</strong> in the bot chat. Return to Lookout to see <strong>Connected</strong>.</li>
      <li>Create an agent if you don’t have one, then send a test notification and check the same bot chat.</li>
    </ol>}
    {status?.available && <div className={actions}>
      {status.connected ? <>
        <p role="status">Connected</p>
        <button className={pillLight} type="button" disabled={busy} onClick={() => void change('test')}>Send test notification</button>
        <button className={pillOutline} type="button" disabled={busy} onClick={() => void change('disconnect')}>Disconnect</button>
      </> : link ? <>
        <a className={pillLight} href={link} target="_blank" rel="noreferrer">Open Telegram <ArrowUpRight size={15} aria-hidden /></a>
        <button className={pillOutline} type="button" disabled={busy} onClick={() => void change('link')}>Refresh link</button>
        <p className={hint} role="status">The private link expires after 10 minutes.</p>
      </> : <button className={pillLight} type="button" disabled={busy} onClick={() => void change('link')}>Connect Telegram</button>}
    </div>}
    {status?.connected && testQueued && <p role="status" className={hint}>Test notification queued. Check your bot chat in Telegram.</p>}
  </section>
}
