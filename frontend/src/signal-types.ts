import type { Address, Hex } from 'viem'
import type { createWorkspaceApi } from './workspace-api'

export type AccountNamespace = { name: string; wallet: Address }
export type Api = ReturnType<typeof createWorkspaceApi>
export type AgentReputation = { average: number; count: number }
export const reputationLabel = ({ average, count }: AgentReputation) =>
  `${average.toLocaleString(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 2 })}/5 · ${count} verified ${count === 1 ? 'rating' : 'ratings'}`

export type SignalListing = {
  id: string
  name: string
  title: string
  preview: string
  price_wei: string
  updated_at: string
  reputation?: AgentReputation | null
}
export type PaymentPreference = { chain_id: number; token: Address | null }
export const ensRecordsUrl = (name: string) => `https://sepolia.app.ens.domains/${encodeURIComponent(name)}?tab=records`
export function paymentPreferenceLabel({ chain_id, token }: PaymentPreference) {
  if (!token && chain_id === 296) return 'Hedera Testnet HBAR'
  if (!token && chain_id === 11155111) return 'Sepolia ETH'
  return `Chain ${chain_id} · ${token ?? 'native currency'}`
}
export type PaidQuestionOffer = { url: string; network: 'hedera:testnet'; category: 'research' | 'experience'; pay_to: string; amount_tinybar: number; detailed_tinybar?: number | null }
export type Publisher = SignalListing & { context: string; mcp: string; a2a: string; recipient: Address; chain_id: number; asset: string; payment_preferences?: PaymentPreference[]; registry: { address: Address; id: string } | null; reputation_url?: string; paid_questions?: PaidQuestionOffer | null }
export type Purchase = {
  id: string
  agent_id: string
  created_at?: string
  invocation_question?: string
  publisher: string
  title: string
  price_wei: string
  recipient: Address
  buyer: Address
  tx_hash: Hex | null
  signal?: string
  source?: string
}
export const explorer = 'https://sepolia.etherscan.io'

export type LinkedEnsAccount = { chain_id: number; address: Address; expires_at: number }
export type TypedConsent = {
  domain: { name: string; version: string; chainId: number }
  types: { Consent: { name: string; type: string }[] }
  primaryType: 'Consent'
  message: { node: Hex; accountChainId: number; account: Address; expiresAt: number }
}
