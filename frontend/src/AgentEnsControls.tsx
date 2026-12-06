import { useState } from 'react'
import { ChevronDown, Wallet } from 'lucide-react'
import type { LinkedEnsAccount } from './signal-types'
import { requestApi } from './workspace-api'
import { chevron, mono, pillOutline, recordBody, recordSummary } from './ui'

const networkName = (chain: number) => chain === 296 ? 'Hedera Testnet' : 'Sepolia'

export function LinkedAccounts({ publisherId }: { publisherId: string }) {
  const [accounts, setAccounts] = useState<LinkedEnsAccount[] | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  function load() {
    if (loading) return
    setLoading(true)
    setError('')
    void requestApi<LinkedEnsAccount[]>(`/v1/discover/${publisherId}/accounts`).then(setAccounts)
      .catch((cause: Error) => setError(cause.message))
      .finally(() => setLoading(false))
  }

  return <details className="group" onToggle={(event) => {
    if (event.currentTarget.open && !accounts) load()
  }}><summary className={recordSummary}><Wallet size={17} aria-hidden /> Linked accounts <ChevronDown size={16} aria-hidden className={chevron} /></summary>
    <div className={recordBody}>
      {error && <div className="grid justify-items-start gap-1"><p role="alert">{error}</p>
        <button type="button" className={pillOutline} onClick={load}>Try again</button></div>}
      {!accounts && !error && <p role="status">Verifying signed account associations…</p>}
      {accounts?.length === 0 && <p>No signed account associations.</p>}
      {accounts?.map((account) => <div className="grid justify-items-start gap-1" key={`${account.chain_id}:${account.address}`}>
        <span>{networkName(account.chain_id)}</span><code className={mono}>{account.address}</code>
      </div>)}
    </div>
  </details>
}
