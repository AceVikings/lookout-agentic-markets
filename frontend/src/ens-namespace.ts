import {
  concatHex, encodeAbiParameters, encodeDeployData, encodeFunctionData, getAddress, getCreate2Address,
  keccak256, parseAbi, toHex, zeroAddress, type Address, type Hex,
} from 'viem'
import { packetToBytes } from 'viem/ens'
import { registrarBytecode } from './ens-registrar-bytecode'
import { sepoliaReader, waitForSepolia } from './sepolia-wallet'

// The Sepolia ENSv2 Universal Helper and Verifiable Factory.
const helper = getAddress('0xd453e5bdb62cc3bea84341b1e306319c8ffd7dfe')
const factory = getAddress('0xda70306c98e97ece36f997a21368e53298572991')
const resolverImpl = getAddress('0x115eb53f0c60696633855f90b138178fb40b2b2c')
const registryImpl = getAddress('0x0822d199699f0a9d378617817a1439663234a126')
const create2 = getAddress('0x4e59b44847b379578588920ca78fbf26c0b4956c')
const registrarRoles = (1n << 0n) | (1n << 16n)
const registrarAbi = parseAbi([
  'constructor(address, address)', 'function commit(bytes32)',
  'function commitments(address, bytes32) view returns (uint256)',
  'function claim(string, address, address, bytes32) returns (uint256)',
])
const helperAbi = parseAbi([
  'function findExactOwner(bytes) view returns (address)',
  'function findExactRegistry(bytes) view returns (address)',
])
const factoryAbi = parseAbi([
  'function predictProxyAddress(address, uint256) view returns (address)',
  'function deployProxy(address, uint256, bytes) returns (address)',
])
const resolverAbi = parseAbi([
  'function initialize((address account, uint256 roleBitmap)[], bytes[])',
  'function setAddress(bytes, uint256, bytes)',
])
const registryAbi = parseAbi([
  'function initialize((address account, uint256 roleBitmap)[])',
  'function hasRoles(uint256, uint256, address) view returns (bool)',
  'function grantRootRoles(uint256, address) returns (bool)',
])
type Send = (transaction: { to: Address; data: Hex }) => Promise<Hex>
const dns = (name: string) => toHex(packetToBytes(name))

export async function claimLookoutAccount(label: string, owner: Address, send: Send, status: (value: string) => void) {
  if (!/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label) || label.includes('--')) {
    throw new Error('Enter one label using lowercase letters, digits, or single hyphens.')
  }
  const root = 'lookout.eth'
  const name = `${label}.${root}`
  const [existing, rootRegistry, ethRegistry] = await Promise.all([
    sepoliaReader.readContract({ address: helper, abi: helperAbi, functionName: 'findExactOwner', args: [dns(name)] }),
    sepoliaReader.readContract({ address: helper, abi: helperAbi, functionName: 'findExactRegistry', args: [dns(root)] }),
    sepoliaReader.readContract({ address: helper, abi: helperAbi, functionName: 'findExactRegistry', args: [dns('eth')] }),
  ])
  if (existing !== zeroAddress) {
    if (existing.toLowerCase() === owner.toLowerCase()) return name
    throw new Error('That Lookout account name is already taken.')
  }
  if (rootRegistry === zeroAddress || ethRegistry === zeroAddress) throw new Error('The Lookout namespace is unavailable on Sepolia.')
  if (!await sepoliaReader.getBalance({ address: owner })) throw new Error('Fund your wallet with Sepolia ETH for gas first.')

  async function submit(message: string, to: Address, data: Hex) {
    status(message)
    await waitForSepolia(await send({ to, data }))
  }

  const init = encodeDeployData({ abi: registrarAbi, bytecode: registrarBytecode, args: [rootRegistry, ethRegistry] })
  const salt = keccak256(toHex('Lookout account registrar v1'))
  const registrar = getCreate2Address({ from: create2, salt, bytecode: init })
  const hasRoles = await sepoliaReader.readContract({
    address: rootRegistry, abi: registryAbi, functionName: 'hasRoles', args: [0n, registrarRoles, registrar],
  })
  if (!hasRoles) {
    const admin = await sepoliaReader.readContract({
      address: rootRegistry, abi: registryAbi, functionName: 'hasRoles', args: [0n, registrarRoles << 128n, owner],
    })
    if (!admin) throw new Error('Account claims are waiting for the Lookout namespace owner to enable the registrar.')
    if (!await sepoliaReader.getCode({ address: registrar })) {
      await submit('Deploying the Lookout registrar…', create2, concatHex([salt, init]))
    }
    await submit('Authorizing account claims…', rootRegistry, encodeFunctionData({
      abi: registryAbi, functionName: 'grantRootRoles', args: [registrarRoles, registrar],
    }))
  }

  async function deploy(kind: 'resolver' | 'registry') {
    const salt = BigInt(keccak256(toHex(`Lookout ENSv2 ${kind} ${name}`)))
    const predicted = await sepoliaReader.readContract({
      address: factory, abi: factoryAbi, functionName: 'predictProxyAddress', args: [owner, salt],
    })
    if (await sepoliaReader.getCode({ address: predicted })) return predicted
    const roles = kind === 'resolver'
      ? (1n << 0n) | (1n << 4n) | (1n << 24n)
      : (1n << 0n) | (1n << 16n) | (1n << 20n) | (1n << 24n)
    const grant = [{ account: owner, roleBitmap: roles | (roles << 128n) }]
    const parentRecords = [60n, (1n << 31n) | 11155111n].map((coinType) => encodeFunctionData({
      abi: resolverAbi, functionName: 'setAddress', args: [dns(name), coinType, owner],
    }))
    const initializer = kind === 'resolver'
      ? encodeFunctionData({ abi: resolverAbi, functionName: 'initialize', args: [grant, parentRecords] })
      : encodeFunctionData({ abi: registryAbi, functionName: 'initialize', args: [grant] })
    await submit(`Setting up your account ${kind}…`, factory, encodeFunctionData({
      abi: factoryAbi, functionName: 'deployProxy',
      args: [kind === 'resolver' ? resolverImpl : registryImpl, salt, initializer],
    }))
    return predicted
  }

  const resolver = await deploy('resolver')
  const registry = await deploy('registry')
  const key = `lookout:ens-commitment:${owner.toLowerCase()}:${name}`
  const secret = (localStorage.getItem(key) as Hex | null) ?? toHex(crypto.getRandomValues(new Uint8Array(32)))
  localStorage.setItem(key, secret)
  const commitment = keccak256(encodeAbiParameters(
    [{ type: 'string' }, { type: 'address' }, { type: 'address' }, { type: 'address' }, { type: 'bytes32' }],
    [label, owner, registry, resolver, secret],
  ))
  const readCommitment = () => sepoliaReader.readContract({
    address: registrar, abi: registrarAbi, functionName: 'commitments', args: [owner, commitment],
  })
  let committed = await readCommitment()
  if (!committed) {
    await submit('Committing your account name…', registrar, encodeFunctionData({ abi: registrarAbi, functionName: 'commit', args: [commitment] }))
    committed = await readCommitment()
  }

  status('Waiting for the account claim…')
  const deadline = Date.now() + 90_000
  while ((await sepoliaReader.getBlockNumber({ cacheTime: 0 })) <= committed) {
    if (Date.now() > deadline) throw new Error('Sepolia is still processing the commitment. Resume setup to retry.')
    await new Promise((resolve) => setTimeout(resolve, 4000))
  }
  await submit('Claiming your Lookout account name…', registrar, encodeFunctionData({
    abi: registrarAbi, functionName: 'claim', args: [label, registry, resolver, secret],
  }))
  localStorage.removeItem(key)
  return name
}
