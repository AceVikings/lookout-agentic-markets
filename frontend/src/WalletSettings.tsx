import { useEffect, useState } from 'react'
import { Check, Copy, RefreshCw } from 'lucide-react'
import { formatEther, isAddress } from 'viem'
import { hederaReader } from './hedera-wallet'
import { sepoliaReader } from './sepolia-wallet'
import { appPanel, errorText, field, hint, link, pillOutlineSm, sectionHeading } from './ui'
import type { Api } from './signal-types'
import type { WalletAccessState } from './WalletAccess'
import type { WalletSetupProgress, WorkspaceAgent } from './workspace-api'

const networks = [
  { name: 'Hedera Testnet', symbol: 'HBAR', reader: hederaReader },
  { name: 'Sepolia', symbol: 'ETH', reader: sepoliaReader },
] as const

export function WalletSettings({ wallet }: { wallet: WalletAccessState }) {
  const [balances, setBalances] = useState<Partial<Record<'HBAR' | 'ETH', bigint | null>>>({})
  const [refresh, setRefresh] = useState(0)
  const [copy, setCopy] = useState('')
  const address = wallet.address

  useEffect(() => {
    if (!address || !isAddress(address)) return
    let current = true
    for (const { symbol, reader } of networks) {
      void reader.getBalance({ address }).then(
        (value) => { if (current) setBalances((previous) => ({ ...previous, [symbol]: value })) },
        () => { if (current) setBalances((previous) => ({ ...previous, [symbol]: null })) },
      )
    }
    return () => { current = false }
  }, [address, refresh])

  async function copyAddress() {
    if (!address) return
    try {
      await navigator.clipboard.writeText(address)
      setCopy('Address copied')
    } catch {
      setCopy('Select the address to copy it.')
    }
  }

  return <section className={appPanel} aria-labelledby="settings-wallet-title">
    <div className={sectionHeading}>
      <h2 id="settings-wallet-title">{wallet.embeddedWallet ? 'Privy wallet' : 'Personal wallet'}</h2>
      {address && <button className={pillOutlineSm} type="button" onClick={() => { setBalances({}); setRefresh((value) => value + 1) }}>
        <RefreshCw size={14} aria-hidden /> Refresh balances
      </button>}
    </div>
    {address ? <>
      <div>
        <p className={hint}>Deposit address</p>
        <div className="mt-1 flex flex-wrap items-center gap-2">
          <code className="min-w-0 select-all font-mono text-sm [overflow-wrap:anywhere]">{address}</code>
          <button className={pillOutlineSm} type="button" onClick={() => void copyAddress()}>
            {copy === 'Address copied' ? <Check size={14} aria-hidden /> : <Copy size={14} aria-hidden />} Copy address
          </button>
        </div>
        <p className={hint} role="status">{copy}</p>
      </div>
      <dl className="grid gap-3 border-t border-line pt-3 sm:grid-cols-2">
        {networks.map(({ name, symbol }) => <div key={symbol}>
          <dt className={hint}>{name}</dt>
          <dd className="mt-1 font-mono text-sm tabular-nums" aria-live="polite">
            {balances[symbol] === undefined ? 'Loading…' : balances[symbol] === null ? 'Unavailable' : `${formatEther(balances[symbol])} ${symbol}`}
          </dd>
        </div>)}
      </dl>
      <p className={hint}>Use Hedera Testnet for test HBAR and Sepolia for test ETH used by ENS. This address funds your personal wallet. Each agent has a separate governed wallet.</p>
    </> : <p className={hint}>Your wallet address will appear here when your sign-in wallet is ready.</p>}
  </section>
}

type AgentWallet = { agent_id: string; address: string | null; setup_owner: string | null }

export function AgentWalletSettings({ api, agents, wallet, progress, onSetup }: {
  api: Api; agents: WorkspaceAgent[] | null; wallet: WalletAccessState
  progress: Record<string, WalletSetupProgress>; onSetup: (ids: string[]) => Promise<void>
}) {
  const [inventory, setInventory] = useState<AgentWallet[]>()
  const [error, setError] = useState('')
  const [refresh, setRefresh] = useState(0)
  const [submitting, setSubmitting] = useState(false)
  const [recoveryAgent, setRecoveryAgent] = useState('')
  const [receipt, setReceipt] = useState('')
  const [recoveryMessage, setRecoveryMessage] = useState('')
  const completed = Object.values(progress).filter(({ status }) => status === 'ready').length
  const working = submitting || Object.values(progress).some(({ status }) => status === 'working')

  useEffect(() => {
    const controller = new AbortController()
    api<AgentWallet[]>('/v1/agent-wallets', { signal: controller.signal }).then((rows) => {
      if (!controller.signal.aborted) { setInventory(rows); setError('') }
    }).catch((cause: unknown) => {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : 'Couldn’t read agent wallets.')
    })
    return () => controller.abort()
  }, [api, refresh, completed])

  const connected = new Set([wallet.address, ...(wallet.connectedAddresses ?? [])].map((address) => address?.toLowerCase()))
  const activeAgents = new Map(agents?.filter(({ archived }) => !archived).map((agent) => [agent.id, agent]))
  const rows = inventory?.filter(({ agent_id }) => activeAgents.has(agent_id)) ?? []
  const pending = rows.filter(({ agent_id, address, setup_owner }) => !address && progress[agent_id]?.status !== 'ready'
    && (!setup_owner || connected.has(setup_owner.toLowerCase())))
  const batch = [...pending.filter(({ setup_owner }) => setup_owner), ...pending.filter(({ setup_owner }) => !setup_owner)]

  async function setup(ids: string[]) {
    setSubmitting(true)
    try {
      await onSetup(ids)
    } finally {
      setSubmitting(false)
      setRefresh((value) => value + 1)
    }
  }

  async function attachDeployment(agentId: string) {
    const transaction = receipt.trim()
    if (!/^0x[\da-f]{64}$/i.test(transaction)) {
      setRecoveryMessage('Enter the Hedera Testnet deployment transaction hash from HashScan.')
      return
    }
    setSubmitting(true)
    setRecoveryMessage('')
    try {
      const result = await api<{ address?: string; pending?: boolean }>(`/v1/agents/${agentId}/wallet/setup/confirm`, {
        method: 'POST', body: JSON.stringify({ transaction }),
      })
      if (result.pending || !result.address) {
        setRecoveryMessage('Hedera is still indexing this receipt. Try attaching it again after it appears on HashScan.')
        return
      }
      setReceipt('')
      setRecoveryMessage('Deployment verified. Resume setup to finish any remaining approvals.')
      setRefresh((value) => value + 1)
    } catch (cause) {
      setRecoveryMessage(cause instanceof Error ? cause.message : 'Couldn’t verify this deployment.')
    } finally {
      setSubmitting(false)
    }
  }

  return <section className={appPanel} aria-labelledby="agent-wallets-title">
    <div className={sectionHeading}>
      <h2 id="agent-wallets-title">Agent wallets</h2>
      {batch.length > 1 && <button className={pillOutlineSm} type="button" disabled={working || !wallet.address}
        onClick={() => void setup(batch.map(({ agent_id }) => agent_id))}>Set up {batch.length} wallets</button>}
    </div>
    {error && <p className={errorText} role="alert">{error} <button className={pillOutlineSm} type="button"
      onClick={() => setRefresh((value) => value + 1)}>Retry</button></p>}
    {!error && (!inventory || !agents ? <p className={hint} role="status">Loading agent wallets…</p>
      : !rows.length ? <p className={hint}>Active agents will appear here.</p> : <>
      {rows.some(({ address }) => !address) && <p className={hint}>Your connected owner wallet pays Hedera Testnet fees. Review the setup to continue. You can resume here if you stop.</p>}
      <ul className="divide-y divide-line">
        {rows.map(({ agent_id, address, setup_owner }) => {
          const state = progress[agent_id]
          const wrongOwner = !!setup_owner && !connected.has(setup_owner.toLowerCase())
          return <li key={agent_id} className="flex flex-wrap items-center justify-between gap-2 py-3">
            <div className="min-w-0">
              <h3 className="text-sm font-medium [overflow-wrap:anywhere]">{activeAgents.get(agent_id)?.name}</h3>
              {address ? <a className={`${link} max-w-full break-all font-mono text-xs`} href={`https://hashscan.io/testnet/contract/${address}`}
                target="_blank" rel="noreferrer">{address}</a>
                : <p className={state?.status === 'pending' ? errorText : hint} aria-live="polite">
                  {state?.text ?? (wrongOwner ? `Connect the original owner wallet (${setup_owner}).`
                    : setup_owner ? 'Setup started' : 'Setup needed')}</p>}
            </div>
            {!address && state?.status !== 'ready' && (wrongOwner && wallet.connectAnother
              ? <button className={pillOutlineSm} type="button" onClick={wallet.connectAnother}>Connect owner wallet</button>
              : <button className={pillOutlineSm} type="button" disabled={working || !wallet.address || wrongOwner}
                onClick={() => void setup([agent_id])}>{setup_owner ? 'Resume setup' : 'Set up wallet'}</button>)}
            {!address && setup_owner && !wrongOwner && <details className="w-full text-[13px]" onToggle={(event) => {
              if (event.currentTarget.open && recoveryAgent !== agent_id) {
                setRecoveryAgent(agent_id)
                setReceipt('')
                setRecoveryMessage('')
              }
            }}>
              <summary className="w-fit cursor-pointer text-muted">Already approved the deployment?</summary>
              <form className="mt-2 flex flex-wrap items-end gap-2" onSubmit={(event) => {
                event.preventDefault()
                void attachDeployment(agent_id)
              }}>
                <label className="grid min-w-[220px] flex-1 gap-1">
                  Deployment transaction hash
                  <input className={field} placeholder="0x…" value={recoveryAgent === agent_id ? receipt : ''}
                    onChange={(event) => { setRecoveryAgent(agent_id); setReceipt(event.target.value) }} spellCheck={false} />
                </label>
                <button className={pillOutlineSm} type="submit" disabled={submitting || recoveryAgent !== agent_id || !receipt.trim()}>Verify deployment</button>
                {recoveryAgent === agent_id && recoveryMessage && <p className={`${hint} w-full`} role="status">{recoveryMessage}</p>}
              </form>
            </details>}
          </li>
        })}
      </ul>
    </>)}
  </section>
}
