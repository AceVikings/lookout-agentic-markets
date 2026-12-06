import { PrivyProvider, useConnectWallet, useLogin, usePrivy, useSendTransaction, useSignMessage, useSignTransaction, useSignTypedData, useWallets } from '@privy-io/react-auth'
import type { ReactNode } from 'react'
import { BaseError, createWalletClient, custom, toHex, type Address, type Chain, type Hex } from 'viem'
import { hederaTestnet, sepolia } from 'viem/chains'
import type { TypedConsent } from './signal-types'
import { hederaReader } from './hedera-wallet'

type WalletTransaction = { to?: Address; data?: Hex; value?: bigint }
export type PolicySignature = Parameters<ReturnType<typeof useSignTypedData>['signTypedData']>[0]

export type WalletAccessState = {
  ready: boolean
  authenticated: boolean
  address?: string
  embeddedWallet?: boolean
  sendSepolia?: (tx: { to: Address; data: Hex; value?: bigint }) => Promise<Hex>
  sendHedera?: (tx: WalletTransaction, signerAddress?: string) => Promise<Hex>
  sendHederaSetup?: (tx: WalletTransaction & { gas: bigint; gasPrice: bigint }, owner: string) => Promise<Hex>
  signConsent?: (data: TypedConsent, signerAddress?: string) => Promise<string>
  connectedAddresses?: string[]
  connectAnother?: () => void
  signHederaPolicy?: (data: PolicySignature) => Promise<string>
  signHederaPolicySetup?: (data: PolicySignature, owner: Address) => Promise<string>
  signIdentity?: (message: string, signerAddress?: string) => Promise<string>
  getAccessToken: () => Promise<string | null>
  login: () => void
  logout: () => Promise<void>
}

function WalletSession({ children }: { children: (wallet: WalletAccessState) => ReactNode }) {
  const { ready, authenticated, getAccessToken, logout } = usePrivy()
  const { wallets } = useWallets()
  const { login } = useLogin()
  const { connectWallet } = useConnectWallet()
  const { sendTransaction } = useSendTransaction()
  const { signMessage } = useSignMessage()
  const { signTransaction } = useSignTransaction()
  const { signTypedData } = useSignTypedData()
  const wallet = wallets.find(({ walletClientType }) => walletClientType === 'privy') ?? wallets[0]
  const signerFor = (address?: string) => address
    ? wallets.find((item) => item.address.toLowerCase() === address.toLowerCase()) : wallet

  function sender(network: Chain) {
    if (!authenticated || !wallet) return undefined
    return async (tx: WalletTransaction, signerAddress?: string): Promise<Hex> => {
      const selectedWallet = signerFor(signerAddress)
      if (!selectedWallet) throw new Error('Reconnect the original owner wallet to continue.')
      if (selectedWallet.walletClientType === 'privy') {
        const { hash } = await sendTransaction(
          { ...tx, value: tx.value === undefined ? undefined : toHex(tx.value), chainId: network.id },
          { address: selectedWallet.address, uiOptions: { showWalletUIs: network.id === hederaTestnet.id } },
        )
        return hash
      }
      await selectedWallet.switchChain(network.id)
      const provider = await selectedWallet.getEthereumProvider()
      const client = createWalletClient({ account: selectedWallet.address as Address, chain: network, transport: custom(provider) })
      return client.sendTransaction(tx)
    }
  }

  async function signPolicy(input: PolicySignature, owner: string, showWalletUIs: boolean) {
    const signer = signerFor(owner)
    if (!signer || Number(input.domain.chainId) !== hederaTestnet.id) {
      throw new Error('Connect the owner wallet and verify this policy targets Hedera Testnet.')
    }
    if (signer.walletClientType === 'privy') {
      return (await signTypedData(input, { address: signer.address, uiOptions: { showWalletUIs } })).signature
    }
    await signer.switchChain(hederaTestnet.id)
    const provider = await signer.getEthereumProvider()
    const domain = [
      { name: 'name', type: 'string' }, { name: 'version', type: 'string' }, { name: 'chainId', type: 'uint256' },
      { name: 'verifyingContract', type: 'address' },
    ]
    return provider.request({
      method: 'eth_signTypedData_v4',
      params: [signer.address, JSON.stringify({ ...input, types: { ...input.types, EIP712Domain: domain } })],
    }) as Promise<Hex>
  }

  const sendHedera = sender(hederaTestnet)
  return children({
    ready,
    authenticated,
    address: authenticated ? wallet?.address : undefined,
    embeddedWallet: wallet?.walletClientType === 'privy',
    sendSepolia: sender(sepolia),
    sendHedera,
    sendHederaSetup: sendHedera ? async ({ gas, gasPrice, ...tx }, owner) => {
      const signer = signerFor(owner)
      if (!signer) throw new Error('Reconnect the original owner wallet to continue.')
      if (signer.walletClientType !== 'privy') return sendHedera(tx, owner)

      // Privy's transaction dialog requires a price feed for the network's gas token.
      const submit = async () => {
        const from = signer.address as Address
        const nonce = await hederaReader.getTransactionCount({ address: from, blockTag: 'pending' })
        const { signature } = await signTransaction(
          { ...tx, from, type: 0, chainId: hederaTestnet.id, gasLimit: gas, gasPrice, nonce },
          { address: from, uiOptions: { showWalletUIs: false } },
        )
        try {
          return await hederaReader.sendRawTransaction({ serializedTransaction: signature })
        } catch (error) {
          const details = error instanceof BaseError ? error.details : ''
          if (details.includes('below configured minimum gas price')) {
            throw new Error('Hedera’s minimum gas price changed. Resume setup to get a fresh fee estimate.')
          }
          throw new Error('Hedera couldn’t confirm submission. Check the owner wallet’s transactions before resuming setup.')
        }
      }
      const lock = `lookout:hedera-owner-sender:${owner.toLowerCase()}`
      return navigator.locks ? navigator.locks.request(lock, submit) : submit()
    } : undefined,
    signHederaPolicy: authenticated && wallet ? (input) => signPolicy(input, wallet.address, true) : undefined,
    signHederaPolicySetup: authenticated && wallet ? (input, owner) => signPolicy(input, owner, false) : undefined,
    connectedAddresses: authenticated ? wallets.map((item) => item.address) : undefined,
    connectAnother: authenticated ? () => connectWallet() : undefined,
    signConsent: authenticated && wallet ? async (input, signerAddress) => {
      const signer = signerFor(signerAddress)
      if (!signer) throw new Error('Connect the operating wallet before signing this association.')
      if (signer.walletClientType === 'privy') {
        return (await signTypedData(input, { address: signer.address, uiOptions: { showWalletUIs: false } })).signature
      }
      await signer.switchChain(sepolia.id)
      const provider = await signer.getEthereumProvider()
      const domain = [
        { name: 'name', type: 'string' }, { name: 'version', type: 'string' }, { name: 'chainId', type: 'uint256' },
      ]
      return provider.request({
        method: 'eth_signTypedData_v4',
        params: [signer.address, JSON.stringify({ ...input, types: { EIP712Domain: domain, ...input.types } })],
      }) as Promise<string>
    } : undefined,
    signIdentity: authenticated && wallet ? async (message, signerAddress) => {
      const signer = signerFor(signerAddress)
      if (!signer) throw new Error('Reconnect the original owner wallet to continue.')
      if (signer.walletClientType === 'privy') {
        return (await signMessage({ message }, { address: signer.address, uiOptions: { showWalletUIs: false } })).signature
      }
      const provider = await signer.getEthereumProvider()
      return createWalletClient({ account: signer.address as Address, transport: custom(provider) }).signMessage({ message })
    } : undefined,
    getAccessToken,
    login,
    logout,
  })
}

export function WalletAccess({ appId, children }: {
  appId: string
  children: (wallet: WalletAccessState) => ReactNode
}) {
  return (
    <PrivyProvider
      appId={appId}
      config={{
        appearance: { theme: 'dark', walletChainType: 'ethereum-only' },
        defaultChain: hederaTestnet,
        supportedChains: [hederaTestnet, sepolia],
        embeddedWallets: { ethereum: { createOnLogin: 'users-without-wallets' } },
      }}
    >
      <WalletSession>{children}</WalletSession>
    </PrivyProvider>
  )
}
