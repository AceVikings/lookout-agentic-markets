import { createPublicClient, http, type Hex } from 'viem'
import { sepolia } from 'viem/chains'

export const sepoliaReader = createPublicClient({ chain: sepolia, transport: http() })

export async function waitForSepolia(hash: Hex) {
  const receipt = await sepoliaReader.waitForTransactionReceipt({ hash, timeout: 60_000 })
  if (receipt.status !== 'success') throw new Error('The Sepolia transaction reverted.')
}
