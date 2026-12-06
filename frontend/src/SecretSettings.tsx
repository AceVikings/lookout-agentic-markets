import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Plus } from 'lucide-react'
import type { Api } from './signal-types'
import { dialogBox, dialogForm, errorText, field, hint, pillLightSm, pillOutlineSm } from './ui'

type Secret = { name: string; updated_at: string }
type Secrets = { available: boolean; encrypted_transport: boolean; secrets: Secret[] }

const transportKey = import.meta.env.VITE_SECRETS_TRANSPORT_PUBLIC_KEY
const encode = (bytes: Uint8Array) => btoa(Array.from(bytes, (byte) => String.fromCharCode(byte)).join(''))

export async function sealSecret(name: string, value: string) {
  const subtle = crypto.subtle
  if (!transportKey || !subtle) throw new Error('Secure secret submission is unavailable.')
  const publicKey = await subtle.importKey('spki', Uint8Array.from(atob(transportKey), (byte) => byte.charCodeAt(0)),
    { name: 'RSA-OAEP', hash: 'SHA-256' }, false, ['wrapKey'])
  const key = await subtle.generateKey({ name: 'AES-GCM', length: 256 }, true, ['encrypt'])
  const nonce = crypto.getRandomValues(new Uint8Array(12))
  const text = new TextEncoder()
  const [wrapped, ciphertext] = await Promise.all([
    subtle.wrapKey('raw', key, publicKey, 'RSA-OAEP'),
    subtle.encrypt({ name: 'AES-GCM', iv: nonce, additionalData: text.encode(name) }, key, text.encode(value)),
  ])
  return { wrapped_key: encode(new Uint8Array(wrapped)), nonce: encode(nonce), ciphertext: encode(new Uint8Array(ciphertext)) }
}

export function SecretSettings({ api }: { api: Api }) {
  const [data, setData] = useState<Secrets | null>(null)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [remove, setRemove] = useState('')
  const [editing, setEditing] = useState('')
  const [editorOpen, setEditorOpen] = useState(false)
  const dialog = useRef<HTMLDialogElement>(null)
  const value = useRef<HTMLInputElement>(null)
  const pending = useRef(false)
  const canSave = data?.available && (data.encrypted_transport ? !!transportKey : import.meta.env.DEV)

  useEffect(() => {
    const controller = new AbortController()
    void api<Secrets>('/v1/secrets', { signal: controller.signal }).then(setData).catch((err: Error) => {
      if (!controller.signal.aborted) setError(err.message)
    })
    return () => controller.abort()
  }, [api])

  async function change(action: () => Promise<void>) {
    if (pending.current) return
    pending.current = true
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await action()
      setData(await api<Secrets>('/v1/secrets'))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not update the secret.')
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const input = value.current
    if (!input?.value || !data || !canSave) return
    if (!editing && data.secrets.some((secret) => secret.name === name)) {
      setError('This key already exists. Use Replace on its row to change the value.')
      return
    }
    void change(async () => {
      const plaintext = input.value
      input.value = ''
      const fields = data.encrypted_transport ? await sealSecret(name, plaintext) : { value: plaintext }
      await api<Secret>('/v1/secrets', { method: 'POST', body: JSON.stringify({ name, ...fields }) })
      dialog.current?.close()
      setNotice(`${name} saved.`)
    })
  }

  function openEditor(key = '') {
    setEditing(key)
    setName(key)
    setError('')
    setEditorOpen(true)
    dialog.current?.showModal()
    if (key) value.current?.focus()
  }

  return <section className="grid gap-3.5" aria-labelledby="secret-vault-title">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div><h2 id="secret-vault-title" className="mb-1 text-[17px] font-medium tracking-[-0.015em]">Secrets</h2>
        <p className={hint}>Values are encrypted and private to your workspace.</p></div>
      <button className={pillLightSm} type="button" disabled={!canSave || busy} onClick={() => openEditor()}>
        <Plus size={16} aria-hidden /> Add secret
      </button>
    </div>
    {error && !editorOpen && <p className={errorText} role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {!data && !error && <p role="status">Loading secrets…</p>}
    {data && !canSave && <p role="status">Secret storage is currently unavailable.</p>}
    {data && <div className="overflow-hidden rounded-md border border-line">
      <table className="w-full table-fixed border-collapse text-[13px] [&_:is(th,td)]:px-[clamp(7px,1.5vw,14px)] [&_:is(th,td)]:py-2 [&_:is(th,td)]:text-left">
        <thead className="bg-sidebar text-muted [&_th]:font-medium"><tr><th scope="col" className="w-[46%]">Key</th><th scope="col" className="w-1/5">Value</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>
          {data.secrets.length === 0 && <tr><td colSpan={3} className="!py-8 !text-center text-muted">No secrets saved</td></tr>}
          {data.secrets.map(({ name: key }) => <tr key={key} className="border-t border-line">
            <th scope="row" className="font-medium [overflow-wrap:anywhere]"><code>{key}</code></th>
            <td className="text-muted"><span aria-hidden>••••••</span><span className="sr-only">Encrypted value</span></td>
            <td><div className="flex flex-wrap justify-end gap-x-2 gap-y-0.5 [&_button]:min-h-10 [&_button]:text-muted [&_button:hover:not(:disabled)]:text-fg">
              {remove === key ? <>
                <button type="button" disabled={busy} aria-label={`Confirm removal of ${key}`} onClick={() => void change(async () => {
                  await api(`/v1/secrets/${encodeURIComponent(key)}/remove`, { method: 'POST' })
                  setRemove('')
                  setNotice(`${key} removed.`)
                })}>Confirm removal</button>
                <button type="button" disabled={busy} onClick={() => setRemove('')}>Cancel</button>
              </> : <>
                <button type="button" disabled={!canSave || busy} aria-label={`Replace ${key}`} onClick={() => openEditor(key)}>Replace</button>
                <button type="button" disabled={busy} aria-label={`Remove ${key}`} onClick={() => setRemove(key)}>Remove</button>
              </>}
            </div></td>
          </tr>)}
        </tbody>
      </table>
    </div>}
    <dialog ref={dialog} className={dialogBox} aria-labelledby="secret-editor-title"
      onCancel={(event) => { if (busy) event.preventDefault() }}
      onClose={() => { if (value.current) value.current.value = ''; setEditorOpen(false); setName(''); setEditing(''); setError('') }}>
      <form className={dialogForm} onSubmit={save}>
        <h2 id="secret-editor-title" className="mb-2 text-xl font-medium">{editing ? 'Replace secret' : 'Add secret'}</h2>
        <label>Key<input className={field} name="secret-name" value={name} onChange={(event) => setName(event.target.value)}
          pattern="[A-Za-z][A-Za-z0-9_\x2D]{0,63}" maxLength={64} placeholder="MARKET_DATA_TOKEN" required
          readOnly={!!editing} disabled={busy} autoComplete="off" spellCheck={false} /></label>
        <label>Value<input className={field} ref={value} type="password" autoComplete="new-password" maxLength={16384} required disabled={busy} spellCheck={false} /></label>
        {error && <p className={errorText} role="alert">{error}</p>}
        <div className="flex flex-wrap justify-end gap-2">
          <button className={pillOutlineSm} type="button" disabled={busy} onClick={() => dialog.current?.close()}>Cancel</button>
          <button className={pillLightSm} disabled={!canSave || busy}>{editing ? 'Replace secret' : 'Save secret'}</button>
        </div>
      </form>
    </dialog>
  </section>
}
