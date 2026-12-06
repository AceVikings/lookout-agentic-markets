import { useEffect, useState } from 'react'
import { formatEther, formatUnits, type Address } from 'viem'
import { enableOwnerWithdrawals, readOwnerActions, sendOwnerAction, type OwnerAction } from './governed-wallet-owner'
import type { WalletAccessState } from './WalletAccess'
import type { Api } from './signal-types'
import { appPanel, errorText, hint, link, pillOutline } from './ui'

export function GovernedWalletOwner({ address, executor, wallet, api, agentId, onRevocation }: {
  address: Address
  executor?: Address
  wallet: WalletAccessState
  api: Api
  agentId: string
  onRevocation: () => Promise<void>
}) {
  const [state, setState] = useState<Awaited<ReturnType<typeof readOwnerActions>>>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [receipt, setReceipt] = useState('')
  const [pending, setPending] = useState('')
  const [amount, setAmount] = useState('')
  const [revision, setRevision] = useState(0)
  const walletAddress = wallet.address

  useEffect(() => {
    let cancelled = false
    if (walletAddress) {
      async function refresh() {
        try {
          const current = await readOwnerActions(address, walletAddress!, executor)
          if (!cancelled) setState(current)
        } catch {
          if (!cancelled) setError('Couldn’t read the governed wallet. Refresh to try again.')
        }
      }
      void refresh()
      const timer = window.setInterval(() => void refresh(), 30_000)
      return () => { cancelled = true; window.clearInterval(timer) }
    }
  }, [address, executor, walletAddress, revision])

  if (!walletAddress || state === null) return <p className={hint}>Connect the governed account owner’s wallet to manage withdrawals or revoke an executor.</p>

  async function submit(action: OwnerAction | 'enable-withdrawals') {
    setBusy(true)
    setError('')
    setReceipt('')
    setPending('')
    try {
      if (action === 'request-revocation') await onRevocation()
      if (action === 'enable-withdrawals') {
        const result = await enableOwnerWithdrawals(api, wallet, agentId)
        setReceipt(result.receipt ?? '')
        if (result.pending) setPending(`${result.pending} Select Enable owner withdrawals to resume.`)
      } else {
        setReceipt(await sendOwnerAction(address, wallet, action, amount.trim(), executor))
      }
      setAmount('')
      setRevision((version) => version + 1)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Couldn’t submit the Hedera transaction.')
    } finally {
      setBusy(false)
    }
  }

  const actions = (kind: 'withdrawal' | 'revocation', releaseTime: bigint, timestamp: bigint) => <>
    <p>{releaseTime > timestamp
      ? `Approval opens ${new Date(Number(releaseTime) * 1000).toLocaleString()}.`
      : 'The timelock has ended. The owner can approve or cancel this request.'}</p>
    <div className="flex flex-wrap gap-2">
      <button className={pillOutline} type="button" disabled={busy || releaseTime > timestamp}
        onClick={() => void submit(`approve-${kind}`)}>Approve {kind}</button>
      <button className={pillOutline} type="button" disabled={busy} onClick={() => void submit(`cancel-${kind}`)}>Cancel {kind}</button>
    </div>
  </>

  return <section className={appPanel} aria-label="Governed wallet owner controls">
    <h2>Governed wallet owner controls</h2>
    {error && <p className={errorText} role="alert">{error} <button className={pillOutline} type="button"
      onClick={() => { setError(''); setRevision((version) => version + 1) }}>Refresh</button></p>}
    {pending && <p className={hint} role="status">{pending}</p>}
    {receipt && <a className={link} href={`https://hashscan.io/testnet/transaction/${receipt}`} target="_blank" rel="noreferrer">View transaction on HashScan</a>}
    {!state && !error && <p className={hint} role="status">Reading Bloxchain…</p>}
    {state && <>
      <h3>Withdraw HBAR</h3>
      <p>{formatEther(state.balance)} HBAR available. Withdrawals return HBAR to the owner wallet after the Bloxchain timelock and owner approval.</p>
      {!state.withdrawalsEnabled
        ? <button className={`${pillOutline} self-start`} type="button" disabled={busy}
          onClick={() => void submit('enable-withdrawals')}>Enable owner withdrawals</button>
        : state.withdrawal
        ? <><p>{formatUnits(state.withdrawal.params.value, 8)} HBAR requested.</p>{actions('withdrawal', state.withdrawal.releaseTime, state.timestamp)}</>
        : <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => { event.preventDefault(); void submit('request-withdrawal') }}>
          <label className="grid gap-1 text-sm">Amount in HBAR
            <input className="w-36 rounded-sm border border-line bg-sidebar px-2 py-1.5 text-fg" value={amount} onChange={(event) => setAmount(event.target.value)}
              inputMode="decimal" autoComplete="off" required />
          </label>
          <button className={pillOutline} type="submit" disabled={busy || !state.balance}>Request withdrawal</button>
        </form>}
      {executor && <>
        <h3>Paid-question executor</h3>
        <p>Requesting revocation suspends new spending in Lookout. Final approval after the timelock removes this executor’s on-chain broadcaster permission.</p>
        {state.revocation ? actions('revocation', state.revocation.releaseTime, state.timestamp)
          : state.executorEnabled ? <button className={`${pillOutline} self-start`} type="button" disabled={busy || state.busyBroadcaster}
            onClick={() => void submit('request-revocation')}>Request executor revocation</button>
            : <p>{state.busyBroadcaster ? 'A different broadcaster change is pending.' : 'This executor has no on-chain broadcaster permission.'}</p>}
        {state.busyBroadcaster && state.executorEnabled && <p>Finish the existing broadcaster change before requesting revocation.</p>}
      </>}
    </>}
  </section>
}
