import { decodeAbiParameters, encodeFunctionData, keccak256, parseAbi, parseUnits, stringToHex,
  toFunctionSelector, zeroAddress, type Address } from 'viem'
import { configureOwnerPolicy, hederaReader } from './hedera-wallet'
import type { WalletAccessState } from './WalletAccess'
import type { Api } from './signal-types'

const abi = parseAbi([
  'struct Payment { address recipient; uint256 nativeTokenAmount; address erc20TokenAddress; uint256 erc20TokenAmount; }',
  'struct Params { address requester; address target; uint256 value; uint256 gasLimit; bytes32 operationType; bytes4 executionSelector; bytes executionParams; }',
  'struct Record { uint256 txId; uint256 releaseTime; uint8 status; Params params; bytes32 message; bytes32 resultHash; Payment payment; }',
  'struct Permission { bytes4 functionSelector; uint16 grantedActionsBitmap; bytes4[] handlerForSelectors; }',
  'function owner() view returns (address)',
  'function getBroadcasters() view returns (address[])',
  'function getPendingTransactions() view returns (uint256[])',
  'function getTransaction(uint256 id) view returns (Record)',
  'function getActiveRolePermissions(bytes32 role) view returns (Permission[])',
  'function executeWithTimeLock(address target, uint256 value, bytes4 selector, bytes params, uint256 gasLimit, bytes32 operation) returns (uint256)',
  'function approveTimeLockExecution(uint256 id) returns (uint256)',
  'function cancelTimeLockExecution(uint256 id) returns (uint256)',
  'function updateBroadcasterRequest(address next, address current) returns (uint256)',
  'function updateBroadcasterDelayedApproval(uint256 id) returns (uint256)',
  'function updateBroadcasterCancellation(uint256 id) returns (uint256)',
])
const nativeTransfer = toFunctionSelector('__bloxchain_native_transfer__()')
const nativeOperation = keccak256(stringToHex('NATIVE_TRANSFER'))
const broadcasterUpdate = keccak256(stringToHex('BROADCASTER_UPDATE'))
const ownerRole = keccak256(stringToHex('OWNER_ROLE'))
const pending = 1
const cancelled = 4
const completed = 5
const same = (a?: string, b?: string) => !!a && !!b && a.toLowerCase() === b.toLowerCase()

export async function readOwnerActions(address: Address, walletAddress: string, executor?: Address) {
  const owner = await hederaReader.readContract({ address, abi, functionName: 'owner' })
  if (!same(owner, walletAddress)) return null
  const contract = { address, abi, account: owner } as const
  const [ids, broadcasters, permissions, balance, block] = await Promise.all([
    hederaReader.readContract({ ...contract, functionName: 'getPendingTransactions' }),
    hederaReader.readContract({ ...contract, functionName: 'getBroadcasters' }),
    hederaReader.readContract({ ...contract, functionName: 'getActiveRolePermissions', args: [ownerRole] }),
    hederaReader.getBalance({ address }),
    hederaReader.getBlock(),
  ])
  const records = await Promise.all(ids.map((id) => hederaReader.readContract({
    ...contract, functionName: 'getTransaction', args: [id],
  })))
  const requests = records.filter(({ params, status }) => status === pending && same(params.requester, owner))
  const withdrawal = requests.find(({ params }) => params.operationType === nativeOperation
    && params.executionSelector === nativeTransfer && same(params.target, owner) && params.executionParams === '0x')
  const change = records.find(({ status, params }) => status === pending && params.operationType === broadcasterUpdate)
  const removal = change && executor && same(change.params.requester, owner) && same(change.params.target, address)
    ? decodeAbiParameters([{ type: 'address' }, { type: 'address' }], change.params.executionParams)
    : undefined
  const revocation = removal && same(removal[0], zeroAddress) && same(removal[1], executor) ? change : undefined
  const permission = permissions.find(({ functionSelector }) => functionSelector === nativeTransfer)
  return { owner, withdrawal, revocation, busyBroadcaster: !!change && !revocation, balance, timestamp: block.timestamp,
    withdrawalsEnabled: ((permission?.grantedActionsBitmap ?? 0) & 7) === 7,
    executorEnabled: broadcasters.some((address) => same(address, executor)) }
}

export function enableOwnerWithdrawals(api: Api, wallet: WalletAccessState, agentId: string) {
  return configureOwnerPolicy(api, wallet, `/v1/agents/${agentId}/wallet/withdrawal`, 'enabled')
}

export type OwnerAction = 'request-withdrawal' | 'approve-withdrawal' | 'cancel-withdrawal'
  | 'request-revocation' | 'approve-revocation' | 'cancel-revocation'

export async function sendOwnerAction(address: Address, wallet: WalletAccessState, action: OwnerAction, value: string, executor?: Address) {
  if (!wallet.address || !wallet.sendHedera) throw new Error('Connect the governed account owner’s wallet.')
  const state = await readOwnerActions(address, wallet.address, executor)
  if (!state) throw new Error('Connect the governed account owner’s wallet.')
  let data
  let record
  if (action === 'request-withdrawal') {
    if (!state.withdrawalsEnabled) throw new Error('Enable owner withdrawals on Bloxchain first.')
    if (state.withdrawal) throw new Error('Finish or cancel the pending withdrawal first.')
    if (!/^\d{1,12}(?:\.\d{1,8})?$/.test(value)) throw new Error('Enter an HBAR amount with up to eight decimal places.')
    const amount = parseUnits(value, 8)
    if (!amount || parseUnits(value, 18) > state.balance) throw new Error('Enter an amount within your governed wallet balance.')
    data = encodeFunctionData({ abi, functionName: 'executeWithTimeLock',
      args: [state.owner, amount, nativeTransfer, '0x', 0n, nativeOperation] })
  } else if (action === 'request-revocation') {
    if (!executor || !state.executorEnabled || state.revocation || state.busyBroadcaster) {
      throw new Error('The executor is inactive or another broadcaster change is pending.')
    }
    data = encodeFunctionData({ abi, functionName: 'updateBroadcasterRequest', args: [zeroAddress, executor] })
  } else {
    const withdrawal = action.endsWith('withdrawal')
    const approve = action.startsWith('approve')
    record = withdrawal ? state.withdrawal : state.revocation
    if (!record || (approve && record.releaseTime > state.timestamp)) {
      throw new Error('No matching request is ready for this operation.')
    }
    const functionName = withdrawal
      ? approve ? 'approveTimeLockExecution' : 'cancelTimeLockExecution'
      : approve ? 'updateBroadcasterDelayedApproval' : 'updateBroadcasterCancellation'
    data = encodeFunctionData({ abi, functionName, args: [record.txId] })
  }
  await hederaReader.call({ to: address, account: state.owner, data })
  const hash = await wallet.sendHedera({ to: address, data })
  const receipt = await hederaReader.waitForTransactionReceipt({ hash, timeout: 60_000 })
  if (receipt.status !== 'success') throw new Error(`The Hedera transaction reverted. Receipt ${hash}`)
  if (record) {
    const settled = await hederaReader.readContract({
      address, abi, account: state.owner, functionName: 'getTransaction', args: [record.txId],
    })
    if (settled.status !== (action.startsWith('approve') ? completed : cancelled)) {
      throw new Error(`Bloxchain did not complete the operation. Receipt ${hash}`)
    }
  }
  return hash
}
