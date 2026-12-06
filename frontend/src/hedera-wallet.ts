import { createPublicClient, formatEther, http, toFunctionSelector, type Address, type Hex } from 'viem'
import { hederaTestnet } from 'viem/chains'
import type { Api } from './signal-types'
import type { PolicySignature, WalletAccessState } from './WalletAccess'

export const hederaReader = createPublicClient({ chain: hederaTestnet, transport: http(undefined, { timeout: 8_000, retryCount: 1 }) })
type PreparedWallet = { address?: Address; owner?: Address; recovery?: Address; data?: Hex; deployment_hash?: Hex }
type WalletStage = { address?: Address; stage?: number; pending?: boolean }

export type WalletSetupApproval = { owner: string; fee: bigint; stage?: number }
export type ConfirmWalletSetup = (approval: WalletSetupApproval) => Promise<boolean>

type OwnerTransaction = { to?: Address; data: Hex }

async function ownerTransactionFees(account: Address, tx: OwnerTransaction) {
  const [balance, gas, quotedGasPrice] = await Promise.all([
    hederaReader.getBalance({ address: account }),
    hederaReader.estimateGas({ account, ...tx }),
    hederaReader.getGasPrice(),
  ])
  // HashIO's minimum gas price can move between the quote and broadcast.
  const gasPrice = (quotedGasPrice * 120n + 99n) / 100n
  const fee = gas * gasPrice
  if (balance < fee) {
    throw new Error(`This step needs about ${formatEther(fee)} test HBAR in the owner wallet for the network fee. Fund the owner wallet, then resume setup.`)
  }
  return { gas, gasPrice, fee }
}

export async function createGovernedWallet(api: Api, wallet: WalletAccessState, agent: string, recovery: Address,
  progress: (message: string) => void, confirm: ConfirmWalletSetup) {
  const run = () => provisionGovernedWallet(api, wallet, agent, recovery, progress, confirm)
  return navigator.locks ? navigator.locks.request(`lookout:agent-wallet:${agent}`, run) : run()
}

async function provisionGovernedWallet(api: Api, wallet: WalletAccessState, agent: string, recovery: Address,
  progress: (message: string) => void, confirm: ConfirmWalletSetup) {
  if (!wallet.address || !wallet.signIdentity || !wallet.sendHederaSetup) throw new Error('Connect your wallet to set up a governed account.')
  const send = wallet.sendHederaSetup
  const base = `/v1/agents/${agent}/wallet/setup`
  const existing = await api<PreparedWallet>(base)
  if (existing.address) return existing.address
  const owner = existing.owner ?? wallet.address
  const connected = [wallet.address, ...(wallet.connectedAddresses ?? [])]
  if (!connected.some((address) => address.toLowerCase() === owner.toLowerCase())) {
    throw new Error('Reconnect the original owner wallet to resume this account.')
  }
  const storage = `lookout:hedera-wallet:${agent}:${owner.toLowerCase()}`
  recovery = existing.recovery ?? recovery
  if (!existing.deployment_hash && !localStorage.getItem(`${storage}:deploy`) && !await hederaReader.getBalance({ address: owner as Address })) {
    throw new Error('Your personal wallet needs test HBAR for deployment fees. Open Settings → Wallet for its funding address, then retry wallet setup.')
  }
  const post = <T>(path: string, body: object) => api<T>(`${base}/${path}`, { method: 'POST', body: JSON.stringify(body) })
  let approved = false
  async function sendOnce(step: string, tx: { to?: Address; data: Hex }) {
    const key = `${storage}:${step}`
    let hash = localStorage.getItem(key) as Hex | null
    if (!hash) {
      const { gas, gasPrice, fee } = await ownerTransactionFees(owner as Address, tx)
      if (!approved) {
        const accepted = await confirm({ owner, fee, stage: step === 'deploy' ? undefined : Number(step.slice(6)) })
        if (!accepted) throw new Error('Wallet setup paused. You can resume it at any time.')
        approved = true
      }
      hash = await send({ ...tx, gas, gasPrice }, owner)
      localStorage.setItem(key, hash)
    }
    const receipt = await hederaReader.waitForTransactionReceipt({ hash, timeout: 60_000 })
    if (receipt.status !== 'success') {
      localStorage.removeItem(key)
      throw new Error('The Hedera setup transaction reverted. You can retry this step.')
    }
    return hash
  }
  let transaction = existing.deployment_hash
  if (!transaction) {
    const { message } = await post<{ message: string }>('challenge', { owner, recovery })
    const prepared = await post<PreparedWallet>('prepare', { owner, recovery, signature: await wallet.signIdentity(message, owner) })
    if (prepared.address) return prepared.address
    if (!prepared.data) throw new Error('The wallet setup could not prepare a deployment.')
    progress('Deploying your governed account on Hedera Testnet…')
    transaction = prepared.deployment_hash ?? await sendOnce('deploy', { data: prepared.data })
  }
  let state = await post<WalletStage>('confirm', { transaction })
  for (let count = 0; state.address && state.stage !== undefined && state.stage < 3 && count < 3; count++) {
    const stage = state.stage
    progress(`Initializing governance on Hedera (${stage + 1} of 3)…`)
    await sendOnce(`stage-${stage}`, { to: state.address, data: toFunctionSelector('initializeNext()') })
    state = await post<WalletStage>('confirm', { transaction })
    if (state.stage === stage) break
  }
  if (!state.address || state.stage !== 3) throw new Error('Hedera is still confirming setup. Confirm again to resume without sending the deployment twice.')
  for (const step of ['deploy', 'stage-0', 'stage-1', 'stage-2']) localStorage.removeItem(`${storage}:${step}`)
  return state.address
}

type ExecutorPrepare = { owner: Address; executor?: Address; data?: Hex; deployment_hash?: Hex; policy_id?: string }
type WalletCall = { to: Address; data: Hex }
type PolicyStep = {
  operation?: string; typed?: PolicySignature; kind?: string; readyAt?: number
  transaction?: WalletCall; executorId?: string; admitted?: boolean
  indexing?: boolean; admissionUnavailable?: boolean
}
type PolicyApproval = { walletTransaction?: WalletCall; transaction?: Hex }

async function confirmHederaTransaction(hash: Hex) {
  const receipt = await hederaReader.waitForTransactionReceipt({ hash, timeout: 60_000 })
  if (receipt.status !== 'success') throw new Error('The Hedera transaction reverted. Check the policy and retry.')
}

export async function activatePaidQuestions(api: Api, wallet: WalletAccessState, agent: string, progress: (message: string) => void) {
  const run = () => activateOwnerPaymentPolicy(api, wallet, agent, progress)
  return navigator.locks ? navigator.locks.request(`lookout:hedera-payment-policy:${agent}`, run) : run()
}

async function activateOwnerPaymentPolicy(api: Api, wallet: WalletAccessState, agent: string, progress: (message: string) => void) {
  const { address, sendHederaSetup, signHederaPolicySetup } = wallet
  if (!address || !sendHederaSetup || !signHederaPolicySetup) throw new Error('Connect the wallet that owns this governed account.')
  const base = `/v1/agents/${agent}/wallet/x402`
  const post = <T>(path: string, body?: object) => api<T>(`${base}/${path}`, { method: 'POST', body: body && JSON.stringify(body) })
  const prepared = await post<ExecutorPrepare>('prepare')
  if (prepared.owner.toLowerCase() !== address.toLowerCase()) throw new Error('Switch to the owner wallet before configuring the policy.')
  const send = async (tx: OwnerTransaction) => {
    const { gas, gasPrice } = await ownerTransactionFees(prepared.owner, tx)
    return sendHederaSetup({ to: tx.to, data: tx.data, gas, gasPrice }, prepared.owner)
  }
  const storage = `lookout:hedera-x402:${agent}:${address.toLowerCase()}:${prepared.policy_id ?? 'initial'}`
  if (!prepared.executor && prepared.data) {
    progress('Deploying the capped Hedera Testnet payment executor…')
    let transaction = prepared.deployment_hash ?? localStorage.getItem(storage) as Hex | null
    if (!transaction) {
      transaction = await send({ data: prepared.data })
      localStorage.setItem(storage, transaction)
    }
    const receipt = await hederaReader.waitForTransactionReceipt({ hash: transaction, timeout: 60_000 })
    if (receipt.status !== 'success') {
      localStorage.removeItem(storage)
      throw new Error('The Hedera executor deployment reverted. You can retry it.')
    }
    const deployed = await post<{ executor?: Address }>('confirm', { transaction })
    if (!deployed.executor) throw new Error('The executor is still confirming. Resume setup when the chain has indexed the receipt.')
    localStorage.removeItem(storage)
  }
  for (let step = 0; step < 8; step++) {
    const next = await post<PolicyStep>('next')
    if (next.operation && next.typed) {
      if (next.kind !== 'Guard' && next.kind !== 'Role' && next.kind !== 'Broadcaster') {
        throw new Error('The paid policy returned an unrecognized permission.')
      }
      progress(next.kind === 'Broadcaster' ? 'Authorizing this exact payment executor with your connected wallet…'
        : next.kind === 'Guard' ? 'Authorizing the exact executor and permitted payment method…'
          : 'Authorizing the delegated signer and payment execution permissions…')
      const signature = await signHederaPolicySetup(next.typed, prepared.owner)
      const approval = await post<PolicyApproval>('approve', { operation: next.operation, signature })
      if (approval.walletTransaction) {
        progress('Submit the signed policy change from your wallet on Hedera Testnet…')
        await confirmHederaTransaction(await send(approval.walletTransaction))
      }
    } else if (next.transaction) {
      progress(next.kind === 'OwnerBroadcaster' ? 'Confirm your wallet as a Hedera configuration broadcaster…'
        : 'Confirm the request to add the payment executor in your wallet…')
      await confirmHederaTransaction(await send(next.transaction))
    } else if (next.readyAt) {
      return `${ownerBroadcastDelay(next.readyAt)} Say “Activate paid questions” then to continue.`
    } else if (next.indexing) {
      return 'Your owner approval is on-chain. Lookout will finish verifying the executor in the background when Hedera indexes it.'
    } else if (next.executorId) {
      if (next.admissionUnavailable) return `Hedera executor ${next.executorId} is configured. The facilitator is temporarily unavailable. Lookout checks admission before paying.`
      return next.admitted
        ? `Paid-question spending is active through Hedera executor ${next.executorId}. Fund the agent’s governed wallet before asking it to buy an answer.`
        : `Hedera executor ${next.executorId} is configured. The payment facilitator must admit this executor before the agent can pay. Your wallet authorization is complete.`
    } else {
      break
    }
  }
  return 'Setup is still confirming. Say “Activate paid questions” to resume from the latest on-chain step.'
}

function ownerBroadcastDelay(readyAt: number) {
  return `Bloxchain’s broadcaster timelock ends ${new Date(readyAt * 1000).toLocaleString()}.`
}

export async function configureOwnerPolicy(api: Api, wallet: WalletAccessState, base: string, done: 'rotated' | 'enabled') {
  const { address, signHederaPolicy, sendHedera } = wallet
  if (!address || !signHederaPolicy || !sendHedera) throw new Error('Connect the governed account owner’s wallet.')
  let receipt: Hex | undefined
  for (let step = 0; step < 4; step++) {
    const next = await api<PolicyStep & { owner?: Address; rotated?: boolean; enabled?: boolean }>(`${base}/prepare`, { method: 'POST' })
    if (next[done]) return { receipt }
    if (next.owner?.toLowerCase() !== address.toLowerCase()) {
      throw new Error('Connect the wallet that owns this governed account before signing.')
    }
    if (next.readyAt) return { receipt, pending: ownerBroadcastDelay(next.readyAt) }
    if (next.transaction) {
      receipt = await sendHedera(next.transaction)
      await confirmHederaTransaction(receipt)
      continue
    }
    if (!next.typed || !next.operation) throw new Error('Bloxchain could not prepare this owner action.')
    const approval = await api<PolicyApproval>(`${base}/approve`, { method: 'POST',
      body: JSON.stringify({ operation: next.operation, signature: await signHederaPolicy(next.typed) }) })
    if (approval.transaction) return { receipt: approval.transaction }
    if (!approval.walletTransaction) throw new Error('Bloxchain did not return a transaction for this action.')
    receipt = await sendHedera(approval.walletTransaction)
    await confirmHederaTransaction(receipt)
  }
  return { receipt, pending: 'Hedera is still confirming the owner action.' }
}

export async function rotatePaymentSigner(api: Api, wallet: WalletAccessState, agent: string) {
  const { pending } = await configureOwnerPolicy(api, wallet, `/v1/agents/${agent}/wallet/signer`, 'rotated')
  if (pending) return `${pending} Say “Rotate payment signer” to resume.`
  return 'Bloxchain replaced the delegated signer. Review the account in Settings → Account & policy, then resume spending when you’re ready.'
}
