import { useEffect, useRef } from 'react'
import { formatEther } from 'viem'
import type { WalletSetupApproval } from './hedera-wallet'
import { dialogBox, hint, pillLight, pillOutline } from './ui'

export function WalletSetupDialog({ agentName, approval, onDecision }: {
  agentName: string
  approval: WalletSetupApproval
  onDecision: (accepted: boolean) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const deploying = approval.stage === undefined

  useEffect(() => {
    dialog.current?.showModal()
  }, [])

  function decide(accepted: boolean) {
    dialog.current?.close()
    onDecision(accepted)
  }

  return <dialog ref={dialog} className={dialogBox} aria-labelledby="wallet-setup-title" aria-describedby="wallet-setup-description"
    onCancel={(event) => { event.preventDefault(); decide(false) }}>
    <div className="grid gap-4">
      <div>
        <h2 id="wallet-setup-title" className="text-lg font-medium">{deploying ? 'Set up agent wallet' : 'Resume agent wallet setup'}</h2>
        <p id="wallet-setup-description" className={hint}>{agentName} · Hedera Testnet</p>
      </div>
      <dl className="grid gap-3 border-y border-line py-4">
        <div><dt className={hint}>Owner wallet</dt><dd className="font-mono text-xs [overflow-wrap:anywhere]">{approval.owner}</dd></div>
        <div><dt className={hint}>Estimated fee for the next transaction</dt><dd className="font-mono text-sm">{formatEther(approval.fee)} test HBAR</dd></div>
      </dl>
      <p className={hint}>{deploying
        ? 'Your owner wallet pays the network fees to deploy this account and initialize its governance in three steps.'
        : `Your owner wallet pays the network fees for the remaining governance steps, starting with step ${(approval.stage ?? 0) + 1} of 3.`}</p>
      <div className="flex flex-wrap justify-end gap-2">
        <button type="button" className={pillOutline} autoFocus onClick={() => decide(false)}>Cancel</button>
        <button type="button" className={pillLight} onClick={() => decide(true)}>{deploying ? 'Set up wallet' : 'Resume setup'}</button>
      </div>
    </div>
  </dialog>
}
