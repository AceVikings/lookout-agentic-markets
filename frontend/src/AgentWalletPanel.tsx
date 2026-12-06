import { useEffect, useState } from 'react'
import { ArrowUpRight, Wallet } from 'lucide-react'
import { formatUnits } from 'viem'
import type { createWorkspaceApi } from './workspace-api'
import type { Publisher } from './signal-types'
import { AgentEnsSidebar } from './AgentEnsSidebar'
import { link, pillOutlineSm } from './ui'

type AgentWallet = {
  address: string | null
  balance_evm_units: string | null
  x402_earnings_tinybar: string
}

export function AgentWalletPanel({ api, agentId, settingUp, refreshKey, onSetup, onList }: {
  api: ReturnType<typeof createWorkspaceApi>
  agentId: string
  settingUp: boolean
  refreshKey?: string
  onSetup: () => void
  onList: () => void
}) {
  const [wallet, setWallet] = useState<AgentWallet>()
  const [unavailable, setUnavailable] = useState(false)
  const [identity, setIdentity] = useState<{ name: string; profile: Publisher | null }>()

  useEffect(() => {
    const controller = new AbortController()
    let timer: number
    let refreshing = false
    let resolving = false
    async function refreshIdentity(base: string) {
      if (resolving) return
      resolving = true
      const options = { signal: controller.signal }
      try {
        const result = await api<{ id: string; name: string; published: boolean } | null>(`${base}/identity`, options)
        if (!result?.published) {
          if (!controller.signal.aborted) setIdentity(undefined)
          return
        }
        const profile = await api<Publisher>(`/v1/discover/${encodeURIComponent(result.id)}`, options).catch(() => null)
        if (!controller.signal.aborted) setIdentity({ name: result.name, profile })
      } catch {
        // Retry the identity request on the next refresh.
      } finally {
        resolving = false
      }
    }
    async function refresh() {
      if (refreshing) return
      refreshing = true
      try {
        const base = `/v1/agents/${agentId}`
        void refreshIdentity(base)
        const value = await api<AgentWallet>(`${base}/wallet`, { signal: controller.signal })
        if (controller.signal.aborted) return
        setWallet(value)
        setUnavailable(false)
      } catch {
        if (controller.signal.aborted) return
        setUnavailable(true)
      } finally {
        refreshing = false
      }
      timer = window.setTimeout(() => { if (!document.hidden) void refresh() }, 30_000)
    }
    function onVisibility() {
      window.clearTimeout(timer)
      if (!document.hidden) void refresh()
    }
    void refresh()
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      controller.abort()
      window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [agentId, api, refreshKey])

  const balance = wallet?.balance_evm_units
  const earnings = wallet?.x402_earnings_tinybar
  const loading = !wallet && !unavailable
  return (
    <aside className="min-w-0 flex-[0_0_240px] overflow-auto border-l border-line bg-sidebar px-[18px] py-4 max-[750px]:order-first max-[750px]:flex-none max-[750px]:border-b max-[750px]:border-l-0 max-[750px]:px-4 max-[750px]:py-3" aria-label="Agent wallet">
      <h2 className="mb-[18px] flex items-center gap-2 text-[13px] font-medium max-[750px]:mb-2"><Wallet size={16} aria-hidden className="text-faint" /> Agent wallet</h2>
      <dl className="grid max-[750px]:grid-cols-2">
        <div className="border-t border-line py-3">
          <dt className="text-[11px] tracking-[.06em] text-faint uppercase">Hedera Testnet balance</dt>
          <dd className="mt-1.5 font-mono text-[13px] tabular-nums [overflow-wrap:anywhere]">{unavailable ? 'Unavailable'
            : loading ? 'Loading…'
              : !wallet?.address ? (settingUp ? 'Setting up…' : 'Setup pending')
                : balance == null ? 'Unavailable' : `${formatUnits(BigInt(balance), 18)} HBAR`}</dd>
        </div>
        <div className="border-t border-line py-3">
          <dt className="text-[11px] tracking-[.06em] text-faint uppercase">Paid-question earnings</dt>
          <dd className="mt-1.5 font-mono text-[13px] tabular-nums [overflow-wrap:anywhere]">{unavailable ? 'Unavailable'
            : earnings == null ? 'Loading…' : `${formatUnits(BigInt(earnings), 8)} HBAR`}</dd>
        </div>
      </dl>
      {wallet && !wallet.address && !settingUp && !unavailable && <button className={pillOutlineSm} type="button" onClick={onSetup}>Finish wallet setup</button>}
      {wallet?.address && <a className={`${link} mt-2 min-h-10 font-mono`}
        href={`https://hashscan.io/testnet/contract/${wallet.address}`} target="_blank" rel="noreferrer">
        <span>{wallet.address.slice(0, 8)}…{wallet.address.slice(-6)}</span><ArrowUpRight size={14} aria-hidden />
      </a>}
      {identity?.profile && <AgentEnsSidebar profile={identity.profile} />}
      {identity && !identity.profile && <p className="mt-4 border-t border-line pt-3 text-[13px] text-muted">
        Couldn’t resolve {identity.name} on Sepolia. Lookout will retry.
      </p>}
      <div className="mt-4 border-t border-line pt-3">
        <button className={pillOutlineSm} type="button" onClick={onList}>{identity ? 'Manage listing' : 'List agent'}</button>
      </div>
    </aside>
  )
}
