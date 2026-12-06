import type { AgentAppearance } from './Agents'
import type { AgentReputation } from './signal-types'

export type WorkspaceAgent = {
  id: string; name: string; threshold_bps: number | null; appearance?: AgentAppearance | null
  paused?: boolean; archived?: boolean; spending_suspended?: boolean
}
export type WalletSetupProgress = { status: 'working' | 'ready' | 'pending'; text: string }
export type AgentControl = 'pause' | 'resume' | 'archive' | 'restore' | 'suspend_spending' | 'resume_spending'
export type PaidQuestionDecision = 'approve' | 'deny' | 'always'
export type WatchStatus = {
  running: boolean
  next_check_at: string | null
  last_check_at: string | null
  watch_summary: string | null
  memory_summary: string | null
  last_error: string | null
}
export type AgentTurn = { id: string; instruction: string; acknowledgement: string; archived: boolean; created_at: string }
type ToolCallEntry = {
  kind: 'tool_call'
  id: string
  tool: string
  status: 'running' | 'completed' | 'error'
  text: string
  at: string
}
export type AgentActivity = {
  id: string
  created_at: string
  status: 'running' | 'completed' | 'failed' | 'interrupted'
  entries: (ToolCallEntry | { kind?: undefined; text: string; at: string })[]
  draft: string
}
export type DiscoveredAgent = {
  id: string; name: string; context: string; title: string; reputation?: AgentReputation | null
  a2a?: string; mcp?: string
}
export type AgentCallOffer = {
  listing_id: string
  name: string
  price_wei: string
  x402_id?: string | null
  amount_tinybar?: number | null
  x402_status?: string | null
  x402_transaction?: string | null
}
export type HederaProposal = {
  id: string
  action: string
  title: string
  rationale: string
  amount_tinybar: number | null
  account: string | null
  tx_hash: string | null
  status: 'proposed' | 'research_only' | 'queued' | 'executing' | 'confirmed' | 'declined' | 'review' | 'unavailable' | 'reverted'
  expires_at: string
}
export type AgentUpdate = {
  id: string
  kind: 'welcome' | 'information' | 'access' | 'progress' | 'result' | 'signal' | 'agent_discovery' | 'agent_call_offer' | 'agent_reply' | 'hedera_proposal'
  text: string
  connector: Connector | null
  response: string | null
  discovery?: { requested: boolean; matches: DiscoveredAgent[] } | null
  call_offer?: AgentCallOffer | null
  hedera_proposal?: HederaProposal | null
  created_at: string
}
export const connectorLabels = { market_data: 'SaucerSwap quotes', public_rss: 'Hiero release feed' }
export type Connector = keyof typeof connectorLabels
export type RequestResponse = { answer: string } | { decision: 'allow' | 'allow_always' | 'decline' }
export type Observation = { rate_bps: number; source: string }
export type Run = {
  id: string
  agent_id: string
  status: 'queued' | 'running' | 'succeeded' | 'failed'
  observation: Observation
  result: { kind?: 'opportunity' | 'no_match'; error?: string } | null
  created_at: string
}
export type PolicyTerms = {
  action: 'supply_hbar' | 'ask_paid_question'
  approval: 'owner' | 'delegated'
  max_per_action_tinybar: number
  budget_tinybar: number
  expires_at: string
  recipient_scope?: 'any_external' | 'specific_external' | null
  seller_name?: string | null
}
export type Execution = {
  account: { chain_id: number; address: string; signer_address: string } | null
  latest_draft: { id: string; terms: PolicyTerms; status: 'draft' } | null
  payments?: {
    state: 'off' | 'draft' | 'legacy' | 'configuring' | 'draft_changed' | 'expired' | 'revoked' | 'check_unavailable' | 'awaiting_admission' | 'suspended' | 'active'
    executor_id?: string | null
    executor_address?: string | null
    spent_tinybar?: string
  }
}

export function createWorkspaceApi(getAccessToken: () => Promise<string | null>) {
  async function authorized(options: RequestInit) {
    const token = await getAccessToken()
    if (!token) throw new Error('Your session expired. Sign out and sign in again.')
    const headers = new Headers(options.headers)
    headers.set('Authorization', `Bearer ${token}`)
    if (options.body) headers.set('Content-Type', 'application/json')
    return { ...options, headers }
  }
  const request = async <T>(path: string, options: RequestInit = {}) => requestApi<T>(path, await authorized(options))
  request.activity = async (path: string, signal: AbortSignal, onActivity: (activity: AgentActivity[]) => void) => {
    const response = await fetchApi(path, await authorized({ signal, headers: { Accept: 'text/event-stream' } }))
    if (!response.body || !response.headers.get('Content-Type')?.includes('text/event-stream')) {
      throw new Error('Live activity is unavailable.')
    }
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
    try {
      let pending = ''
      for (;;) {
        const { done, value } = await reader.read()
        if (done) break
        pending += value
        let end: number
        while ((end = pending.indexOf('\n\n')) !== -1) {
          const event = pending.slice(0, end)
          pending = pending.slice(end + 2)
          if (event.startsWith('data: ')) onActivity(JSON.parse(event.slice(6)) as AgentActivity[])
        }
      }
    } finally {
      await reader.cancel().catch(() => {})
      reader.releaseLock()
    }
  }
  return request
}

async function fetchApi(path: string, options: RequestInit): Promise<Response> {
  const base = import.meta.env.VITE_API_BASE_URL?.replace(/\/+$/, '') || '/api'
  let response: Response
  try {
    response = await fetch(`${base}${path}`, { ...options, cache: 'no-store' })
  } catch (error) {
    if (options.signal?.aborted) throw error
    throw new Error('Lookout could not reach the workspace service.')
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new Error(typeof body?.detail === 'string' ? body.detail : `The workspace request failed (${response.status}).`)
  }
  return response
}

export async function requestApi<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetchApi(path, options)
  if (!response.headers.get('Content-Type')?.includes('application/json')) throw new Error('The workspace API endpoint is not configured.')
  return response.json() as Promise<T>
}
