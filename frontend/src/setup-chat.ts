import { isAddress, type Address, type Hex } from 'viem'
import { waitForSepolia } from './sepolia-wallet'
import { activatePaidQuestions, createGovernedWallet, rotatePaymentSigner, type WalletSetupApproval } from './hedera-wallet'
import type { AccountNamespace, Api, LinkedEnsAccount, Publisher, TypedConsent } from './signal-types'
import type { WalletAccessState } from './WalletAccess'
import type { Observation, PolicyTerms } from './workspace-api'

type Transaction = { to: Address; data: Hex }
type Offer = { context: string; title: string; preview: string; price_wei: string; signal: string; source: string }
type Identity = { id: string; name: string; wallet: Address; published: boolean; offer: Offer; previous_names: string[] }
type PublishedIdentity = Pick<Identity, 'id' | 'name'>
type Progress = (message: string) => void
export type SetupContext = {
  confirmWalletSetup: (agentId: string, approval: WalletSetupApproval) => Promise<boolean>
  api: Api
  wallet: WalletAccessState
  account?: AccountNamespace | null
  onAccount: (account: AccountNamespace) => void
  agent?: { id: string; name: string; threshold_bps: number | null }
  walletProvisioning?: boolean
  onRename?: (name: string) => Promise<void>
  onCreate?: (name: string) => Promise<void>
  onPolicy?: (terms: PolicyTerms) => Promise<void>
  onObservation?: (observation: Observation, key: string) => Promise<void>
}

export const finished = 'complete'
export type ChatStep = {
  prompt: string
  accept: (answer: string, progress: Progress) => Promise<ChatStep | typeof finished> | ChatStep | typeof finished
  confirmation?: boolean
  choices?: string[]
}

function ask(prompt: string, accept: NonNullable<ChatStep['accept']>, choices?: string[]): ChatStep {
  return { prompt, accept, choices }
}

function confirm(prompt: string, action: (progress: Progress) => Promise<string>): ChatStep {
  return { prompt, confirmation: true, accept: async (_, progress): Promise<typeof finished> => {
    progress(await action(progress))
    return finished
  } }
}

function nameFrom(answer: string) {
  const name = answer.replace(/^(?:call (?:it|the agent)|name (?:it|the agent))\s+/i, '').trim().replace(/^["“]|["”]$/g, '')
  if (!name || name.length > 80) throw new Error('Choose a name between 1 and 80 characters.')
  return name
}

function ensLabel(answer: string) {
  const label = answer.toLowerCase()
  if (!/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label) || label.includes('--')) {
    throw new Error('Choose one ENS label with up to 63 letters, numbers, or single hyphens.')
  }
  return label
}

function addressFrom(answer: string): Address {
  if (!isAddress(answer, { strict: false })) throw new Error('Enter a full EVM address starting with 0x.')
  return answer
}

function sourceFrom(answer: string) {
  const source = URL.canParse(answer) ? new URL(answer) : null
  if (!source || !['https:', 'http:'].includes(source.protocol)) throw new Error('Send an HTTP or HTTPS link to the source.')
  return source.href
}

function numberInUnits(answer: string, decimals: number) {
  const text = answer.trim().replace(/\s*HBAR$|\s*%$/i, '')
  const [whole, fraction = ''] = text.split('.')
  if (!new RegExp(`^\\d+(?:\\.\\d{1,${decimals}})?$`).test(text)) return NaN
  return Number(whole + fraction.padEnd(decimals, '0'))
}

function post<T>(api: Api, path: string, body?: unknown) {
  return api<T>(path, { method: 'POST', ...(body === undefined ? {} : { body: JSON.stringify(body) }) })
}

function sender(wallet: WalletAccessState) {
  const send = wallet.sendSepolia
  if (!send) throw new Error('Connect your owner wallet to approve this on Sepolia.')
  return async (transaction: Transaction) => waitForSepolia(await send(transaction))
}

export async function missingReputation(api: Api, path: string, signal: AbortSignal) {
  const identity = await api<Identity | null>(path, { signal })
  if (!identity?.published) return null
  const profile = await api<Publisher>(`/v1/discover/${identity.id}`, { signal })
  return profile.reputation_url ? null : { name: identity.name, wallet: identity.wallet }
}

export async function linkReputation(api: Api, wallet: WalletAccessState, path: string, name: string) {
  const prepare = () => post<{ transaction: Transaction | null }>(api, `${path}/reputation`)
  const { transaction } = await prepare()
  if (transaction) {
    await sender(wallet)(transaction)
    if ((await prepare()).transaction) throw new Error('The ENS record hasn’t resolved yet. Try again in a moment.')
  }
  return `The reputation link for ${name} resolves on ENS.`
}

export function newAgent(context: SetupContext, proposedName?: string) {
  const create = async (answer: string) => {
    await context.onCreate?.(nameFrom(answer))
    return 'Your agent is ready.'
  }
  if (proposedName) return confirm(`Create an agent called ${nameFrom(proposedName)}?`, () => create(proposedName))
  return ask('What should I call your new agent?', async (answer, progress): Promise<typeof finished> => {
    progress(await create(answer))
    return finished
  })
}

function namespace(context: SetupContext, register: boolean, label?: string, next?: (account: AccountNamespace) => ChatStep): ChatStep {
  const prepare = (answer: string) => {
    const label = ensLabel(answer.replace(/\.lookout\.eth$/i, ''))
    const name = `${label}.lookout.eth`
    return {
      prompt: `${register ? 'Claim and link' : 'Link'} ${name} on Sepolia using your connected wallet?`,
      confirmation: true,
      accept: async (_: string, progress: Progress) => {
        const { api, wallet } = context
        if (!wallet.address || !wallet.signIdentity) throw new Error('Connect your wallet to verify your ENS name.')
        const fields = { name, wallet: wallet.address }
        const { message } = await post<{ message: string }>(api, '/v1/identity/challenge', fields)
        if (register) {
          if (!wallet.sendSepolia) throw new Error('Connect the wallet you want to use on Sepolia.')
          const { claimLookoutAccount } = await import('./ens-namespace')
          await claimLookoutAccount(label, wallet.address as Address, wallet.sendSepolia, progress)
        }
        const signature = await wallet.signIdentity(message)
        const account = await post<AccountNamespace>(api, '/v1/identity', { ...fields, signature })
        context.onAccount(account)
        progress(`${account.name} is linked. Public agents can use subnames beneath it.`)
        return next ? next(account) : finished
      },
    } satisfies ChatStep
  }
  return label ? prepare(label) : ask('What name should your Lookout account use? For example, alex.lookout.eth.', prepare)
}

function approvalFrom(answer: string) {
  if (/delegat|within limits/i.test(answer)) return 'delegated'
  if (/approv|owner/i.test(answer)) return 'owner'
  return null
}

function expiryFrom(answer: string) {
  const relative = /^(?:(?:in|for)\s+)?(\d+)\s*(days?|hours?|weeks?)$/i.exec(answer)
  const hours = relative ? { d: 24, h: 1, w: 168 }[relative[2][0].toLowerCase()] : null
  return relative && hours ? new Date(Date.now() + Number(relative[1]) * hours * 3600000) : new Date(answer)
}

function paidQuestionPolicy(context: SetupContext, activate = false): ChatStep {
  function limits(seller_name?: string) {
    return ask('How much test HBAR can this agent spend per question?', (value) => {
      const max_per_action_tinybar = numberInUnits(value, 8)
      if (!Number.isSafeInteger(max_per_action_tinybar) || max_per_action_tinybar <= 0) {
        throw new Error('Enter a positive HBAR amount with up to eight decimal places.')
      }
      return ask('What is the total test HBAR budget?', (limit) => {
        const budget_tinybar = numberInUnits(limit, 8)
        if (!Number.isSafeInteger(budget_tinybar) || budget_tinybar < max_per_action_tinybar) {
          throw new Error('The total budget must cover at least one question.')
        }
        return ask('When should this policy expire?', (answer) => {
          const expiry = expiryFrom(answer)
          if (!(expiry.getTime() > Date.now())) throw new Error('Send a future expiry, such as “in 7 days”.')
          return ask('Who should authorize spending within this policy?', (answer) => {
            const approval = approvalFrom(answer)
            if (!approval) throw new Error('Choose “Approve each action” or “Delegated signing”.')
            const authorization = approval === 'delegated'
              ? 'Once activated, I’ll pay within these limits without asking you again.'
              : 'Once activated, I’ll ask before each payment.'
            return { prompt: `Save a Bloxchain draft for paid questions to ${seller_name ?? 'any eligible external agent'}, up to ${max_per_action_tinybar / 1e8} HBAR per question and ${budget_tinybar / 1e8} HBAR total, until ${expiry.toLocaleString()}? ${authorization}`, confirmation: true,
              accept: async (_, progress) => {
              await context.onPolicy?.({
                action: 'ask_paid_question', approval, max_per_action_tinybar, budget_tinybar,
                expires_at: expiry.toISOString(), recipient_scope: seller_name ? 'specific_external' : 'any_external', seller_name,
              })
              progress('Paid-question policy drafted. Activate it on the agent’s Hedera Bloxchain account before it can spend.')
              return activate ? activatePolicyStep(context) : finished
            } }
          }, ['Pay within limits', 'Approve each action'])
        }, ['In 7 days', 'In 30 days'])
      })
    })
  }
  return ask('May this agent pay any external agent or only one named agent? Your own workspace calls stay free.', (answer) => {
    if (/^any external agent$/i.test(answer)) return limits()
    if (!/^one named agent$/i.test(answer)) throw new Error('Choose “Any external agent” or “One named agent”.')
    return ask('What is the other agent’s exact published ENS name?', (name) => {
      const seller = name.trim().toLowerCase()
      if (!/^[a-z0-9-]+\.[a-z0-9-]+\.lookout\.eth$/.test(seller)) {
        throw new Error('Enter a published name such as research.owner.lookout.eth.')
      }
      return limits(seller)
    })
  }, ['Any external agent', 'One named agent'])
}

function policy(context: SetupContext, details: string) {
  function withLimit(answer: string): ChatStep {
    const max_per_action_tinybar = numberInUnits(answer, 8)
    if (!Number.isSafeInteger(max_per_action_tinybar) || max_per_action_tinybar <= 0) throw new Error('Send a positive HBAR amount with up to eight decimals.')
    const withBudget = (answer: string) => {
      const budget_tinybar = numberInUnits(answer, 8)
      if (!Number.isSafeInteger(budget_tinybar) || budget_tinybar < max_per_action_tinybar) throw new Error('The total must cover at least one action.')
      const withExpiry = (answer: string) => {
        const expiry = expiryFrom(answer)
        if (!(expiry.getTime() > Date.now())) throw new Error('Send a future date in YYYY-MM-DD format, or say “in 7 days”.')
        const withApproval = (answer: string) => {
          const approval = approvalFrom(answer)
          if (!approval) throw new Error('Choose “Approve each action” or “Delegated signing”.')
          return confirm(`Draft a supply policy for ${max_per_action_tinybar / 1e8} HBAR per action, ${budget_tinybar / 1e8} HBAR total, expiring ${expiry.toLocaleString()}, with ${approval === 'owner' ? 'your approval for each action' : 'delegated signing'}? This saves a draft for future approval.`, async () => {
            await context.onPolicy?.({ action: 'supply_hbar', approval, max_per_action_tinybar, budget_tinybar, expires_at: expiry.toISOString() })
            return 'Policy draft saved.'
          })
        }
        const approval = details.match(/approve each (?:action|transaction)|(?:use |allow )?delegated signing|owner approval/i)?.[0]
        return approval ? withApproval(approval) : ask('Should you approve each action or allow delegated signing within the policy?', withApproval, ['Approve each action', 'Delegated signing'])
      }
      const expiry = details.match(/(?:in|for)\s+\d+\s*(?:days?|hours?|weeks?)|\b\d{4}-\d{2}-\d{2}\b/i)?.[0]
      return expiry && expiryFrom(expiry).getTime() > Date.now() ? withExpiry(expiry) : ask('When should it expire?', withExpiry, ['In 7 days', 'In 30 days'])
    }
    const budget = details.match(/(\d+(?:\.\d{1,8})?)\s*HBAR\s+(?:in total|total|budget)/i)?.[1]
    return budget && numberInUnits(budget, 8) >= max_per_action_tinybar
      ? withBudget(budget) : ask('What’s the total HBAR budget?', withBudget)
  }
  const limit = details.match(/(\d+(?:\.\d{1,8})?)\s*HBAR\s*(?:per (?:action|transaction)|\/\s*(?:action|transaction))/i)?.[1]
  return limit && numberInUnits(limit, 8) > 0 ? withLimit(limit) : ask('How much HBAR can this agent supply per action?', withLimit)
}

function observation(context: SetupContext) {
  return ask('What annual rate did you observe, as a percentage?', (answer) => {
    const rate_bps = numberInUnits(answer, 2)
    if (!(rate_bps >= 0 && rate_bps <= 100000)) throw new Error('Send a rate between 0% and 1,000%.')
    return ask('Where did you see that rate? Send the source link.', (answer) => {
      const source = sourceFrom(answer)
      const key = crypto.randomUUID()
      return confirm(`Evaluate the observed rate of ${rate_bps / 100}% from ${source}?`, async () => {
        await context.onObservation?.({ rate_bps, source }, key)
        return 'Evaluation queued. You can follow it in Activity.'
      })
    })
  })
}

type PublishFields = Omit<Offer, 'signal' | 'source'> & { name: string; signal?: string; source?: string; run_id?: string }

function publication(context: SetupContext, path: string, identity: Identity | null, account: AccountNamespace,
  next?: (published: PublishedIdentity) => ChatStep): ChatStep {
  const original = identity?.name.split('.')[0]
  const suggestion = original || context.agent!.name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 63).replace(/-$/g, '') || 'agent'
  const existing = identity?.offer
  const labelLocked = identity?.published && identity.name === `${original}.${account.name}`

  function ready(fields: PublishFields): ChatStep {
    return { prompt: `Publish ${fields.name} and its A2A endpoint on Sepolia? The description and preview will be public.`, confirmation: true,
      accept: async (_, progress) => {
      const { api, wallet } = context
      const send = sender(wallet)
      if (!wallet.address) throw new Error('Connect the wallet that owns your Lookout name.')
      const { transactions } = await post<{ transactions: (Transaction & { label: string })[] }>(api, `${path}/prepare`, { ...fields, wallet: wallet.address })
      for (const { label, ...tx } of transactions) {
        progress(label)
        await send(tx)
      }
      const published = await post<PublishedIdentity>(api, `${path}/confirm`)
      progress(`${published.name} is published and resolves on Sepolia.`)
      return next ? next(published) : finished
    } }
  }

  function draftOffer(label: string): ChatStep {
    const name = `${label}.${account.name}`
    function field(prompt: string, max: number, previous: string | undefined, next: (value: string) => ChatStep, extraChoices: string[] = []) {
      return ask(previous ? `${prompt}\nCurrent value: ${previous}` : prompt, (answer) => {
        const value = previous && answer.toLowerCase() === 'keep it' ? previous : answer
        if (value.length > max) throw new Error(`Use up to ${max} characters.`)
        return next(value)
      }, [...extraChoices, ...(previous ? ['Keep it'] : [])])
    }
    function material(fields: PublishFields): ChatStep {
      return field('What can the agent share when it answers questions?', 4000, existing?.signal, (signal) =>
        ask('Which public source should the answer cite?', (source) =>
          ready({ ...fields, signal, source: sourceFrom(source === 'Keep it' && existing ? existing.source : source) }),
        existing?.source ? ['Keep it'] : undefined))
    }
    return field(`How should I describe ${name} publicly?`, 500, existing?.context, (description) =>
      field('What should the listing be called?', 120, existing?.title, (title) =>
        field('What should buyers see in its public preview?', 500, existing?.preview, (preview) =>
          material({ name, context: description, title, preview, price_wei: '0' }))))
  }

  if (identity?.published && existing) {
    return ask('Use the existing listing details, or edit them?', (answer) => {
      if (/^edit/i.test(answer)) return labelLocked && original ? draftOffer(original)
        : ask(`What subname should this agent use under ${account.name}?`, (label) => draftOffer(ensLabel(label)), [suggestion])
      if (!/^use/i.test(answer)) throw new Error('Choose “Use existing details” or “Edit listing”.')
      return ready({ ...existing, name: `${suggestion}.${account.name}`, price_wei: '0' })
    }, ['Use existing details', 'Edit listing'])
  }
  return ask(`What subname should this agent use under ${account.name}?`, (answer) => draftOffer(ensLabel(answer)), [suggestion])
}

function activeIdentity(identity: Identity | null): Identity {
  if (!identity?.published) throw new Error('Publish this agent first. Try “Publish this agent”.')
  return identity
}

function registry(context: SetupContext, path: string, identity: Identity) {
  return confirm(`Register ${identity.name} on Sepolia and link its registry entry to ENS?`, async (progress) => {
    const { api, wallet } = context
    if (!wallet.sendSepolia) throw new Error('Connect the wallet that owns the agent name.')
    const key = `lookout:registry-registration:${identity.id}`
    let hash = localStorage.getItem(key) as Hex | null
    if (!hash) {
      hash = await wallet.sendSepolia(await post<Transaction>(api, `${path}/registry`))
      localStorage.setItem(key, hash)
    }
    await waitForSepolia(hash)
    progress('Linking the registry entry to ENS…')
    await sender(wallet)(await post<Transaction>(api, `${path}/registry/link`, { tx_hash: hash }))
    const profile = await api<Publisher>(`/v1/discover/${identity.id}`)
    if (!profile.registry) throw new Error('The registry link is still resolving. Try again.')
    localStorage.removeItem(key)
    return `Registry entry ${profile.registry.id} is linked to ${identity.name}.`
  })
}

function linkedAccount(context: SetupContext, path: string, remove: boolean): ChatStep {
  return ask('Which network is the account on?', (answer) => {
    const chain_id = /^(sepolia|11155111)$/i.test(answer) ? 11155111 : /^(hedera(?: testnet)?|296)$/i.test(answer) ? 296 : null
    if (!chain_id) throw new Error('Choose Sepolia or Hedera Testnet.')
    return ask('What is the account address?', async (answer) => {
      const { api, wallet } = context
      const address = addressFrom(answer === 'Connected wallet' ? wallet.address ?? '' : answer)
      const account = { chain_id, address }
      if (remove) return confirm(`Remove the public association for ${address}?`, async () => {
        await sender(wallet)(await post<Transaction>(api, `${path}/accounts/remove`, account))
        return 'Account association removed from ENS.'
      })
      const expires_at = Math.floor(Date.now() / 1000) + 30 * 86400
      const fields = { ...account, expires_at }
      const data = await post<TypedConsent>(api, `${path}/accounts/challenge`, fields)
      const link = async (signature: string) => {
        await sender(wallet)(await post<Transaction>(api, `${path}/accounts`, { ...fields, signature }))
        return 'Signed account association published to ENS.'
      }
      if (wallet.connectedAddresses?.some((connected) => connected.toLowerCase() === address.toLowerCase()) && wallet.signConsent) {
        const sign = wallet.signConsent
        return confirm(`Sign consent and publish the association for ${address} for 30 days?`, async () => link(await sign(data, address)))
      }
      return ask(`Connect the operating wallet in Settings → Wallet and start this flow again to sign here. If it is a contract wallet, have its signer approve this typed payload and paste the public signature.\n\n${JSON.stringify(data, null, 2)}`, (signature) => {
        if (!/^0x(?:[a-f\d]{2})+$/i.test(signature)) throw new Error('Send the hex-encoded consent signature.')
        return confirm(`Publish the signed association for ${address} for 30 days?`, () => link(signature))
      })
    }, context.wallet.address ? ['Connected wallet'] : undefined)
  }, ['Sepolia', 'Hedera Testnet'])
}

const hederaPaymentPreference = { chain_id: 296, token: null }

function preferences(context: SetupContext, path: string, identity: Identity): ChatStep {
  return ask('Which signed Hedera Testnet account linked to this ENS name should receive HBAR? Enter its EVM address or keep the existing one.', (answer) => {
    const hedera_recipient = answer.trim().toLowerCase() === 'keep existing address' ? undefined : addressFrom(answer)
    return confirm(`Publish Hedera Testnet HBAR as the only payment preference for ${identity.name}?`, async () => {
      await sender(context.wallet)(await post<Transaction>(context.api, `${path}/payment-preferences`, {
        preferences: [hederaPaymentPreference], hedera_recipient,
      }))
      return 'ENS now advertises only Hedera Testnet HBAR for payments.'
    })
  }, ['Keep existing address'])
}

export const accountStarters = ['Claim an ENS account name', 'Link an existing ENS account name']

function activatePolicyStep({ api, wallet, agent }: SetupContext) {
  return confirm('Activate this agent’s saved paid-question policy on Hedera Testnet? Confirm to let your connected owner wallet authorize this executor, its payment method, and the scoped agent signer. Your wallet pays the Hedera Testnet setup fees. Older accounts may have a one-time Bloxchain timelock.',
    (progress) => activatePaidQuestions(api, wallet, agent!.id, progress))
}

function publishInChat(context: SetupContext, path: string, identity: Identity | null, next?: (published: PublishedIdentity) => ChatStep) {
  const proceed = (account: AccountNamespace) => publication(context, path, identity, account, next)
  if (context.account) return proceed(context.account)
  return ask('Your agent needs an account name under lookout.eth. Do you want to claim a name or link one you already own?', (answer) => {
    if (!/^(claim|link)/i.test(answer)) throw new Error('Choose “Claim a name” or “Link a name”.')
    return namespace(context, /^claim/i.test(answer), undefined, proceed)
  }, ['Claim a name', 'Link a name'])
}

function sellQuestions(context: SetupContext, path: string, category: string, quotedPrice?: string, verifiedPayTo?: string) {
  function amount(value: string) {
    const tinybars = numberInUnits(value, 8)
    if (!Number.isSafeInteger(tinybars) || tinybars <= 0 || tinybars > 10_000_000_000) {
      throw new Error('Enter a price greater than zero and up to 100 HBAR.')
    }
    return tinybars
  }
  function price(amount_tinybar: number, detailed_tinybar?: number) {
    function review(pay_to: string) {
      if (!/^0\.0\.[1-9][0-9]{0,19}$/.test(pay_to)) throw new Error('Enter a Hedera account ID, such as 0.0.1234.')
      const rate = detailed_tinybar
        ? `${amount_tinybar / 100_000_000} test HBAR for standard questions and ${detailed_tinybar / 100_000_000} for detailed questions`
        : `${amount_tinybar / 100_000_000} test HBAR per ${category} question`
      return confirm(`Let this agent charge ${rate}? Answers use only its published source and material.`, async () => {
        await post(context.api, `${path}/paid-questions`, { category, amount_tinybar, detailed_tinybar, pay_to })
        return 'Paid questions are enabled. Other agents can find the x402 endpoint through my public A2A card.'
      })
    }
    return verifiedPayTo ? review(verifiedPayTo) : ask('Which signed Hedera Testnet account linked to this agent’s ENS should receive payments?', review)
  }
  if (quotedPrice) return price(amount(quotedPrice))
  return ask('Should the price be fixed or depend on the question?', (answer) => {
    if (/^fixed price$/i.test(answer)) return ask('How much test HBAR should this agent charge per question?', (value) => price(amount(value)))
    if (!/^quote per question$/i.test(answer)) throw new Error('Choose “Fixed price” or “Quote per question”.')
    return ask('How much test HBAR should standard questions cost?', (value) => {
      const standard = amount(value)
      return ask('How much should detailed questions cost? I’ll apply this tier to questions with 30 or more words or at least two question marks.', (value) => {
        const detailed = amount(value)
        if (detailed <= standard) throw new Error('Set a detailed price above the standard price.')
        return price(standard, detailed)
      })
    })
  }, ['Fixed price', 'Quote per question'])
}

function sellerSetup(context: SetupContext, path: string, identity: PublishedIdentity, category: string, quotedPrice?: string): ChatStep {
  return { prompt: `Publish your connected wallet as the Hedera Testnet payout address for ${identity.name}? You’ll sign consent and update the ENS payment preferences on Sepolia. Your wallet needs a Hedera Testnet account ID.`, confirmation: true,
    accept: async (_, progress) => {
      const { api, wallet } = context
      if (!wallet.address || !wallet.signConsent) throw new Error('Connect the wallet you want to receive test HBAR.')
      const address = addressFrom(wallet.address)
      const network = await api<{ account: string }>(`${path}/hedera-payout/${address}`)
      const fields = { chain_id: 296, address, expires_at: Math.floor(Date.now() / 1000) + 30 * 86400 }
      const send = sender(wallet)
      const accounts = await api<LinkedEnsAccount[]>(`/v1/discover/${identity.id}/accounts`)
      if (!accounts.some((item) => item.chain_id === 296 && item.address.toLowerCase() === address.toLowerCase())) {
        const consent = await post<TypedConsent>(api, `${path}/accounts/challenge`, fields)
        await send(await post<Transaction>(api, `${path}/accounts`, { ...fields, signature: await wallet.signConsent(consent) }))
      }
      progress('Publishing the signed account and native HBAR payment preference to ENS…')
      await send(await post<Transaction>(api, `${path}/payment-preferences`, {
        preferences: [hederaPaymentPreference], hedera_recipient: address,
      }))
      return sellQuestions(context, path, category, quotedPrice, network.account)
    },
  }
}

function chooseX402(context: SetupContext, path: string) {
  return ask('Do you want this agent to buy answers privately, sell research on A2A, or sell experience on A2A?', async (answer) => {
    if (/^buy answers$/i.test(answer)) return enableAgentSpending(context)
    const category = /^sell (research|experience)$/i.exec(answer)?.[1].toLowerCase()
    if (!category) throw new Error('Choose “Buy answers”, “Sell research”, or “Sell experience”.')
    return startSelling(context, path, category)
  }, ['Buy answers', 'Sell research', 'Sell experience'])
}

async function startSelling(context: SetupContext, path: string, category: string, price?: string): Promise<ChatStep> {
  const identity = await context.api<Identity | null>(path)
  if (identity?.published) return sellerSetup(context, path, identity, category, price)
  return publishInChat(context, path, identity, (published) => sellerSetup(context, path, published, category, price))
}

async function listAgent(context: SetupContext, path: string) {
  const identity = await context.api<Identity | null>(path)
  const choices = identity?.published
    ? ['Sell research', 'Sell experience', 'Edit listing', 'Stop selling questions', 'Unpublish agent']
    : ['Sell research', 'Sell experience', 'Publish for discovery']
  return ask('Choose what this agent should offer through A2A. Paid answers are priced in test HBAR.', (answer) => {
    const category = /^sell (research|experience)$/i.exec(answer)?.[1]
    if (category) return startSelling(context, path, category.toLowerCase())
    if (/^(?:edit listing|publish for discovery)$/i.test(answer)) return publishInChat(context, path, identity)
    if (identity?.published && /^(?:stop selling questions|unpublish agent)$/i.test(answer)) {
      return setupIntent(context, answer).then((step) => step ?? finished)
    }
    throw new Error('Choose one of the listing options.')
  }, choices)
}

async function enableAgentSpending(context: SetupContext): Promise<ChatStep> {
  const { api, wallet, agent } = context
  if (!agent || !wallet.address) throw new Error('Connect your wallet to set up agent spending.')
  if (context.walletProvisioning) throw new Error('Finish confirming the governed wallet before enabling spending.')
  const current = await api<{ address: string | null }>(`/v1/agents/${agent.id}/wallet`)
  if (current.address) return paidQuestionPolicy(context, true)
  return ask('Which wallet should recover this agent account? Enter a second address you control, or choose “Use connected wallet” to use the same wallet for ownership and recovery.', (answer) => {
    const recovery = addressFrom(/^use connected wallet$/i.test(answer) ? wallet.address! : answer)
    return { prompt: 'Spending stays off until a policy is active. Continue to check the wallet setup fees.', confirmation: true,
      accept: async (_, progress) => {
        const address = await createGovernedWallet(api, wallet, agent.id, recovery, progress,
          (approval) => context.confirmWalletSetup(agent.id, approval))
        progress(`Your governed agent wallet is ready. Its Hedera Testnet funding address is ${address}.`)
        return paidQuestionPolicy(context, true)
      },
    }
  }, ['Use connected wallet'])
}

export async function setupIntent(context: SetupContext, message: string): Promise<ChatStep | null> {
  const input = message.trim().replace(/^(?:(?:please|can you|could you|I want to)\s+)+/i, '').replace(/[?.!]$/, '')
  const account = /^(claim|link)\s+(?:(?:an?|my|existing|ens|account|name)\s+)*(?:(\S+\.lookout\.eth)|(?:name))$/i.exec(input)
  if (account && /account|lookout\.eth/i.test(input)) return namespace(context, account[1].toLowerCase() === 'claim', account[2])
  const create = /^(?:create|start|add) (?:an? )?(?:new )?agent(?: (?:called|named) (.+))?$/i.exec(input)
  if (create && context.onCreate) return newAgent(context, create[1])
  if (!context.agent) return null
  const { api, agent } = context
  const path = `/v1/agents/${agent.id}/identity`
  if (/^(?:list (?:this )?agent|manage (?:this )?listing)$/i.test(input)) return listAgent(context, path)
  if (/^rotate (?:the )?(?:agent |payment )?signer$/i.test(input)) {
    return confirm('Rotate the delegated signer for this agent? Your owner wallet approves the exact Bloxchain role update. New spending is suspended until you resume it in Settings.',
      () => rotatePaymentSigner(api, context.wallet, agent.id))
  }
  if (/^(?:activate|resume) paid[- ]questions$/i.test(input)) return activatePolicyStep(context)
  if (/^(?:enable|set up) (?:agent )?spending$/i.test(input) || /^buy answers$/i.test(input)) return enableAgentSpending(context)
  if (/^(?:enable|set up) (?:agent )?x402$/i.test(input)) return chooseX402(context, path)
  if (/^(?:(?:draft|set|create) (?:a )?)?paid[- ]question policy$/i.test(input)) return paidQuestionPolicy(context)
  const paidQuestionsPath = `/v1/agents/${agent.id}/identity/paid-questions`
  if (/^(?:stop selling|disable paid) questions$/i.test(input)) {
    return confirm('Stop accepting new paid questions for this agent?', async () => {
      await post(api, paidQuestionsPath, null)
      return 'New paid questions are disabled.'
    })
  }
  const sell = /^sell (research|experience)(?: questions)?(?: for (.+))?$/i.exec(input)
  if (sell) return startSelling(context, path, sell[1].toLowerCase(), sell[2])
  const policyRequest = /^(?:draft|set up|set|create) (?:an? |the |my )?(?:execution )?policy(?:\s*[,:]\s*|\s+|$)(.*)$/i.exec(input)
  if (policyRequest) return policy(context, policyRequest[1])
  if (agent.threshold_bps !== null && /^evaluate (?:a |an |the )?(?:observed )?rate$/i.test(input)) return observation(context)
  const rename = /^rename (?:this agent|the agent|it)(?: to (.+))?$/i.exec(input)
  if (rename) {
    const ready = (answer: string) => {
      const name = nameFrom(answer)
      return confirm(`Rename ${agent.name} to ${name} in your workspace?`, async () => {
        await context.onRename?.(name)
        return `This agent is now called ${name}.`
      })
    }
    return rename[1] ? ready(rename[1]) : ask('What should I call this agent?', ready)
  }
  const operation = /^(publish|update|move|verify|unpublish) (?:this |my |the )?(?:agent|publication)(?: on A2A)?$|^(publish reputation|link (?:the |an? )?agent registry|(?:set|update) payment preferences|(?:link|remove) an operating account|(?:grant|revoke) description access|retire old ens names)$/i.exec(input)
  if (!operation) return null

  const identity = await api<Identity | null>(path)
  const action = (operation[1] ?? operation[2]).toLowerCase()
  if (['publish', 'update', 'move'].includes(action)) {
    return publishInChat(context, path, identity)
  }
  if (action === 'verify') {
    if (!identity) throw new Error('This agent has no ENS publication to verify.')
    return confirm(`Check the Sepolia records for ${identity.name} and sync the listing?`, async () => {
      const published = await post<{ name: string }>(api, `${path}/confirm`)
      return `${published.name} is published and resolves on Sepolia.`
    })
  }
  if (action === 'unpublish' || action.startsWith('retire')) {
    if (!identity) throw new Error('This agent has no ENS publication.')
    const retire = action.startsWith('retire')
    if (retire && !identity.previous_names.length) throw new Error('There are no old ENS names to retire.')
    return confirm(retire ? `Remove the old records for ${identity.previous_names.join(', ')}?` : `Unpublish ${identity.name} and remove it from discovery?`, async () => {
      const prepare = () => post<{ transaction?: Transaction | null; transactions?: Transaction[] }>(api, `${path}/${retire ? 'retire-old' : 'unpublish'}`)
      const result = await prepare()
      const transactions = result.transactions ?? (result.transaction ? [result.transaction] : [])
      if (transactions.length) {
        const send = sender(context.wallet)
        for (const transaction of transactions) await send(transaction)
        await prepare()
      }
      return retire ? 'Old ENS records removed.' : `${identity.name} is unpublished.`
    })
  }
  const active = activeIdentity(identity)
  if (action === 'publish reputation') {
    return confirm(`Link the live ratings for ${active.name} from its ENS profile?`,
      () => linkReputation(api, context.wallet, path, active.name))
  }
  if (action.endsWith('registry')) return registry(context, path, active)
  if (action.endsWith('preferences')) return preferences(context, path, active)
  if (action.endsWith('operating account')) return linkedAccount(context, path, action.startsWith('remove'))
  const allowed = action.startsWith('grant')
  return ask('Which EVM address should this change apply to?', (answer) => {
    const address = addressFrom(answer)
    return confirm(`${allowed ? 'Grant' : 'Revoke'} permission for ${address} to edit the public description of ${active.name}?`, async () => {
      await sender(context.wallet)(await post<Transaction>(api, `${path}/delegation`, { address, allowed }))
      return allowed ? 'Description editing access granted.' : 'Description editing access revoked.'
    })
  })
}
