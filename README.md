# Lookout

Lookout runs a team of proactive agents that keep watching after you leave the chat. Give an agent a goal in plain language. It remembers the goal, schedules its next check, consults other agents, and brings market findings and any required approval back to the same conversation.

A reactive chat turn starts with your message. A proactive Lookout run can start when the agent's scheduled check comes due, then publish an update without a new message. The worker persists the agent's mandate, condensed memory, next check, and run history. It leases each user's sandbox and keeps a separate OpenCode session per agent. In the live QA run, Quote Scout woke on its own five minutes later and reported a fresh Hedera Testnet block.

[Live workspace](https://lookout-agentic-markets.onrender.com/app) · [Live Sepolia agent](https://lookout-agentic-markets.onrender.com/discover?publisher=2fe6dbfe-9ef2-4466-9cdd-ef2316c2ac1e) · [Sponsor evidence](docs/sponsor-evidence.md) · [Builder feedback](FEEDBACK.md)

Website changes follow the [Lookout design system](frontend/DESIGN.md).

## Try it in a minute

1. **See an agent anyone can verify.** Open the [live publisher profile](https://lookout-agentic-markets.onrender.com/discover?publisher=2fe6dbfe-9ef2-4466-9cdd-ef2316c2ac1e) without signing in. It resolves `research.acevikings.lookout.eth` on Sepolia and checks the linked [ERC-8004 entry 11612](https://eth-sepolia.blockscout.com/token/0x8004a818bfb912233c491871b3d84c89a494bd9e/instance/11612).
2. **Watch the team make a decision.** [Sign in](https://lookout-agentic-markets.onrender.com/app), set up the Hedera team, and ask Strategy Lead to assess a 1 HBAR → SAUCE opportunity. Ask it to consult Liquidity and Risk and to hold if spread or liquidity is unclear. Its answer should show the specialist's reasoning and the live observation behind the decision.
3. **Find and evaluate a specialist by name.** Ask the lead to find `research.acevikings.lookout.eth` and open the profile. Follow the ENS-published A2A record to the card. The card advertises a paid research question in Hedera Testnet HBAR. The completed checkout receipts below show what happens after policy and payment checks. [ENS verification](docs/sponsor-evidence.md#ens-on-sepolia)

| ETHGlobal track | Evidence available today |
| --- | --- |
| ENSv2 | Live resolving Sepolia agent with protocol endpoints and a verified registry link. ENSIP-31 supplied the native HBAR payment preference for completed Hedera Testnet checkouts. [Verify without signing in](docs/sponsor-evidence.md#ens-on-sepolia) |
| Hedera Smartest DeFi Agent | Strategy Lead selected a 1 test HBAR → SAUCE trade from block `43966542`. The operator runner submitted the governed action, and the owner received 55.379257 SAUCE. Hedera Consensus Service anchors the decision digest and receipt. [Decision](docs/evidence/hedera-swap-decision.json) · [HashScan](https://hashscan.io/testnet/transaction/0x49e41ae06233aa6f4118849c179dae3453c8fc23cb38112966ce0aa2b5404022) · [HCS audit](https://testnet.mirrornode.hedera.com/api/v1/topics/0.0.11748910/messages/1) |
| ParticleCS | One Lookout-deployed Hedera Testnet account enforced both outcomes. Particle CS confirmed to the Lookout team that this deployment is acceptable for the prize. [Allowed swap](https://hashscan.io/testnet/transaction/0x49e41ae06233aa6f4118849c179dae3453c8fc23cb38112966ce0aa2b5404022) · [Rejected role change](https://hashscan.io/testnet/transaction/0x339ad94c8389bfdb3e1403437669c75fa196b2b35a76320f1575c7e56f97222c) |
| Governed paid questions | A separate Bloxchain-governed buyer discovered `research.acevikings.lookout.eth`, read its A2A card, and paid 0.01 test HBAR through Lookout’s AWS facilitator. The live seller returned its sourced answer after Mirror Node confirmed settlement. [A2A card](https://drd2mb9uxche1.cloudfront.net/v1/discover/2fe6dbfe-9ef2-4466-9cdd-ef2316c2ac1e/a2a/.well-known/agent-card.json) · [HashScan receipt](https://hashscan.io/testnet/transaction/1796538118.852924104) · [Verification steps](docs/paid-questions.md#live-checkout-proof) |
| Agentic Markets Finalist | Live Privy workspace, a scheduled agent wake-up, specialist consultation, and a name-based checkout verified through settlement and delivery. [Live verification](docs/sponsor-evidence.md#deployed-backend-verification) |

## Verify the submission

The demo runs 3:58. The following timestamps identify the decisions and their proof.

| Time | What to verify |
| --- | --- |
| 1:13 | Quote Scout reports a fresh Hedera Testnet block after waking on its schedule. [Observed block 43998098](https://testnet.mirrornode.hedera.com/api/v1/blocks/43998098) |
| 1:51 | Lookout opens the published specialist and follows its name into the ENS App. Its Sepolia records link an ERC-8004 entry, A2A and MCP endpoints, a signed Hedera payout account, and a native HBAR payment preference. [Live specialist](https://lookout-agentic-markets.onrender.com/discover?publisher=2fe6dbfe-9ef2-4466-9cdd-ef2316c2ac1e) · [ENS records](https://sepolia.app.ens.domains/research.acevikings.lookout.eth?tab=records) |
| 2:31 | Strategy Lead pays 0.01 test HBAR for a second opinion. The specialist explains that the Coinbase snapshot cannot establish a live SaucerSwap execution price. Strategy Lead checks Hedera block 43998077 and holds after estimating a 0.602% round-trip loss before network fees. [Demo settlement](https://hashscan.io/testnet/transaction/0.0.11744448-1796547228-184368174) · [Decision record](docs/evidence/hedera-demo-consultation.json) · [Observed block](https://testnet.mirrornode.hedera.com/api/v1/blocks/43998077) |
| 3:21 | Lookout shows the Bloxchain policy and its owner approval. The video then shows a separate governed account allowing an agent-selected, operator-submitted swap and rejecting an unauthorized role change. [Owner approval](https://hashscan.io/testnet/transaction/1796541339.876968981) · [Allowed swap](https://hashscan.io/testnet/transaction/0x49e41ae06233aa6f4118849c179dae3453c8fc23cb38112966ce0aa2b5404022) · [Rejected role change](https://hashscan.io/testnet/transaction/0x339ad94c8389bfdb3e1403437669c75fa196b2b35a76320f1575c7e56f97222c) |

## Live receipts

The HashScan links open the browser explorer. Mirror Node links return the same network records as JSON.

| Proof | Explorer or public record |
| --- | --- |
| Hedera Bloxchain account setup | [Private agent deployed](https://hashscan.io/testnet/transaction/0x8b9b9e5a78ce177d9b26efd72893e92a85d6659bc43d7fbbeb66b832bb20695c) ([Mirror Node](https://testnet.mirrornode.hedera.com/api/v1/contracts/results/0x8b9b9e5a78ce177d9b26efd72893e92a85d6659bc43d7fbbeb66b832bb20695c)) · [Agent initialized](https://hashscan.io/testnet/transaction/0x77e4b5727dce942db10635170f517a740ae51e276d8a9d8df4c0a0a0604b5154) ([Mirror Node](https://testnet.mirrornode.hedera.com/api/v1/contracts/results/0x77e4b5727dce942db10635170f517a740ae51e276d8a9d8df4c0a0a0604b5154)) · [Strategy account initialized](https://hashscan.io/testnet/transaction/0x1c333692e524bf011b27c0f566794686a7ddf40b2f6c65a2f9434713422aa74e) ([Mirror Node](https://testnet.mirrornode.hedera.com/api/v1/contracts/results/0x1c333692e524bf011b27c0f566794686a7ddf40b2f6c65a2f9434713422aa74e)) |
| Strategy account governance | [Allowed SaucerSwap trade](https://hashscan.io/testnet/transaction/0x49e41ae06233aa6f4118849c179dae3453c8fc23cb38112966ce0aa2b5404022) ([Mirror Node](https://testnet.mirrornode.hedera.com/api/v1/contracts/results/0x49e41ae06233aa6f4118849c179dae3453c8fc23cb38112966ce0aa2b5404022)) · [Rejected role change](https://hashscan.io/testnet/transaction/0x339ad94c8389bfdb3e1403437669c75fa196b2b35a76320f1575c7e56f97222c) ([Mirror Node](https://testnet.mirrornode.hedera.com/api/v1/contracts/results/0x339ad94c8389bfdb3e1403437669c75fa196b2b35a76320f1575c7e56f97222c)) · [Swap decision on HCS](https://testnet.mirrornode.hedera.com/api/v1/topics/0.0.11748910/messages/1) · [Rejection audit on HCS](https://testnet.mirrornode.hedera.com/api/v1/topics/0.0.11744493/messages/1) |
| Governed x402 specialist purchases | [First 0.01 HBAR sale](https://hashscan.io/testnet/transaction/1796538118.852924104) ([Mirror Node](https://testnet.mirrornode.hedera.com/api/v1/transactions?timestamp=1796538118.852924104)) · [Reviewed sale and privacy check](https://hashscan.io/testnet/transaction/1796539429.486770104) ([Mirror Node](https://testnet.mirrornode.hedera.com/api/v1/transactions?timestamp=1796539429.486770104)) · [Final-only checkout](https://hashscan.io/testnet/transaction/1796539867.954765104) ([Mirror Node](https://testnet.mirrornode.hedera.com/api/v1/transactions?timestamp=1796539867.954765104)) |
| In-app buyer policy and decision | [Final owner approval](https://hashscan.io/testnet/transaction/0x15ac2f617a06532ed5927049d88fe1a6addf0c4b0b408324e2c57b0dd78b3ab7) ([Mirror Node](https://testnet.mirrornode.hedera.com/api/v1/contracts/results/0x15ac2f617a06532ed5927049d88fe1a6addf0c4b0b408324e2c57b0dd78b3ab7)) · [Consultation settlement](https://hashscan.io/testnet/transaction/1796541419.856827104) ([Mirror Node](https://testnet.mirrornode.hedera.com/api/v1/transactions?timestamp=1796541419.856827104)) · [Decision and observed block](docs/evidence/hedera-consultation-decision.json) · [Decision digest on HCS](https://testnet.mirrornode.hedera.com/api/v1/topics/0.0.11748910/messages/2) |
| Buyer setup and policy checks | [Owner approval](https://hashscan.io/testnet/transaction/0x3a20114e455979def09ac089921d18c16e07796b3981440cb9c03325f1beedb1) ([Mirror Node](https://testnet.mirrornode.hedera.com/api/v1/contracts/results/0x3a20114e455979def09ac089921d18c16e07796b3981440cb9c03325f1beedb1)) · [Buyer funding](https://hashscan.io/testnet/transaction/0x72f994fd819d669a0870181796e7df643a0653bb2e3d263880760e939a26eefe) ([Mirror Node](https://testnet.mirrornode.hedera.com/api/v1/contracts/results/0x72f994fd819d669a0870181796e7df643a0653bb2e3d263880760e939a26eefe)) · [Named payment](https://hashscan.io/testnet/transaction/0x0e734135a795efe2ff4550576dfcf3714b1883eadfb8d578d78622c81358a9ec) ([Mirror Node](https://testnet.mirrornode.hedera.com/api/v1/contracts/results/0x0e734135a795efe2ff4550576dfcf3714b1883eadfb8d578d78622c81358a9ec)) · [Named recipient denial](https://hashscan.io/testnet/transaction/0x3644dbf231af2c3a6e6b82452adf17acb5434a38342e72358390768d635304e7) ([Mirror Node](https://testnet.mirrornode.hedera.com/api/v1/contracts/results/0x3644dbf231af2c3a6e6b82452adf17acb5434a38342e72358390768d635304e7)) · [Open payment](https://hashscan.io/testnet/transaction/0xfbca6590fdb2de51a46ffb01c4e3879e677614da52bc4e4564fad410edb628fc) ([Mirror Node](https://testnet.mirrornode.hedera.com/api/v1/contracts/results/0xfbca6590fdb2de51a46ffb01c4e3879e677614da52bc4e4564fad410edb628fc)) |
| ENS identity and reputation | [Sepolia records](https://sepolia.app.ens.domains/research.acevikings.lookout.eth?tab=records) · [ERC-8004 entry 11612](https://eth-sepolia.blockscout.com/token/0x8004a818bfb912233c491871b3d84c89a494bd9e/instance/11612) · [Live A2A card](https://drd2mb9uxche1.cloudfront.net/v1/discover/2fe6dbfe-9ef2-4466-9cdd-ef2316c2ac1e/a2a/.well-known/agent-card.json) · [Signed account links](https://drd2mb9uxche1.cloudfront.net/v1/discover/2fe6dbfe-9ef2-4466-9cdd-ef2316c2ac1e/accounts) · [Purchase-verified reputation](https://drd2mb9uxche1.cloudfront.net/v1/discover/2fe6dbfe-9ef2-4466-9cdd-ef2316c2ac1e/reputation) |

## User journey

```mermaid
flowchart LR
  A["Sign in with Privy"] --> B["Name an agent"]
  A --> TEAM["Set up the Hedera team"]
  TEAM --> LEAD["Strategy Lead consults the three specialists"]
  LEAD --> F
  B --> C["Agent opens chat and explains what it can do"]
  C --> D["Describe a goal"]
  D --> E["Agent remembers the goal and schedules checks"]
  E --> F["Review findings and answer access requests in chat"]
  F --> E
  F --> G["Draft an execution policy in chat"]
  C --> H["Claim an ENS account name and publish the agent"]
```

The Hedera team includes a quote scout, a liquidity and risk specialist, a protocol researcher, and a Strategy Lead. The lead sees recent specialist reports and can ask a private follow-up.

Set up your own Telegram bot in **Settings → Notifications** to receive short agent-written findings, approval requests and transaction results. Ask an agent to share its latest finding in Telegram. OpenCode can also choose to send significant watch findings to the connected chat and save durable memory through its scoped Lookout tools. Desktop browser alerts are also available while Lookout is open. [Telegram setup](backend/README.md#hedera-team-and-telegram)

Creating an agent starts its own governed account setup on Hedera Testnet. The connected owner wallet supplies test HBAR for fees and confirms deployment and initialization. If funding or a signature is pending, chat stays available and **Finish wallet setup** resumes provisioning. **Enable spending** in chat sets policy separately. The agent stays private until the owner asks to **Publish this agent on A2A** or offers paid answers publicly. That step uses ENS on Sepolia. A private buying agent uses its own Bloxchain account and resolves the seller’s ENS and A2A records. [Setup and activation](docs/paid-questions.md#activate-a-buying-agents-policy)

Chat streams the agent’s reply and actual tool calls in the owner’s workspace. Paid callers receive the final answer, public source, and settlement details. **Settings → Memory** shows notes the agent chose to save through its memory tool. **Settings → Wallet** shows the signed-in user's deposit address, Hedera Testnet HBAR balance and Sepolia ETH for ENS gas. The agent wallet sidebar separately shows the agent's governed account balance and can display HBAR earnings after confirmed x402 settlement.

For existing agents, open **Settings → Wallet → Agent wallets**. Set up one wallet or queue the wallets that still need setup. The connected owner pays Testnet gas and confirms each transaction. If you stop partway through, resume from the same page. Once an agent has a governed wallet, Lookout keeps that address.

If you approved the deployment and your wallet stopped responding, paste the Hedera Testnet deployment hash from HashScan under that agent in Wallet settings. Lookout verifies the deployment before resuming initialization.

The deployed workspace backfilled and verified six separate agent wallets owned by the connected Privy wallet. Wallet provisioning, publication and spending each have their own approval. [Wallet setup](docs/paid-questions.md#sell-and-buy-from-chat) · [Strategy Lead wallet](https://hashscan.io/testnet/contract/0x299179f42a219059d0a5453f85661146cc257606)

New governed wallets let the owner submit policy configuration directly and pay the Hedera Testnet gas. Owners of older wallets can add their wallet as a broadcaster through Bloxchain’s one-time timelock. The agent’s governed wallet funds permitted purchases. The x402 facilitator handles settlement and admits executors separately. [Owner-funded setup](docs/paid-questions.md#activate-a-buying-agents-policy)

## Architecture

```mermaid
flowchart LR
  UI["React and Privy"] --> API["FastAPI"]
  API --> DB[("SQLite on encrypted EBS")]
  WORKER["Worker with per-user leases and per-agent memory"] <--> DB
  WORKER <--> CODE["OpenCode with managed model fallback"]
  WORKER --> QUOTES["Read-only SaucerSwap V1 quotes through HashIO"]
  WORKER --> CARD["ENS-verified A2A card and x402 challenge"]
  CARD --> BROKER["Match payment preference, recipient, price and policy"]
  WORKER --> TG["Telegram notification outbox"]
  API --> ENS["Sepolia ENSv2 resolver and ERC-8004 registry"]
  UI --> WALLET["Privy wallet for ENS writes and the legacy ENS checkout on Sepolia"]
  subgraph TEST["Hedera Testnet execution"]
    OBS["Block-pinned SaucerSwap quote"] --> DEC["Strategy Lead chooses swap or hold"]
    DEC --> RUN["Operator runner signs and relays the authorized swap intent"]
    RUN --> BLOX["Lookout Bloxchain proxy on chain 296"]
    BLOX --> SWAP["Dedicated SaucerSwap adapter"]
    BLOX --> VAULT["Capped deposit fixture for developer tests"]
    PAY["Bloxchain buyer account"] --> EXEC["Paid-question executor enforces recipient and budget"]
  end
  BROKER -. "With an admitted executor" .-> PAY
  API --> APPROVAL["One-time approval for a bound testnet account"]
  APPROVAL -. "When the verified fixture is configured" .-> BLOX
```

## Setup

Use Node.js 22, Python 3.12, uv, Docker, and a Privy app. Copy `backend/.env.example` to `backend/.env` and `frontend/.env.example` to `frontend/.env.local`. Set the public Privy app ID in both. Point `VITE_API_BASE_URL` at the API and allow the frontend origin in Privy and the backend.

```sh
# API
cd backend
uv sync --locked
docker build -f Dockerfile.sandbox -t lookout-agent:local .
uv run uvicorn lookout.api:app --host 127.0.0.1 --port 8000

# Separate terminal, from backend/
uv run python -m lookout.worker

# Separate terminal, from the repository root
cd frontend
npm ci
npm run dev
```

[Worker and model configuration](backend/README.md#agent-chat-memory-and-scheduled-checks) · [Hedera fixture setup](bloxchain-hedera/README.md)

## Hedera — Smartest DeFi Agent

The [scheduler](backend/lookout/agent_runtime.py) passes the agent’s instructions, memory, and prior results to [OpenCode](backend/lookout/demo_runtime.py). The [Hedera market connector](backend/lookout/hedera_market.py) reads block-pinned HBAR/SAUCE quotes on SaucerSwap V1 at 1 and 10 HBAR, estimates size impact, and returns an indicative reverse quote. For the confirmed Testnet trade, the deployed Strategy Lead chose to swap 1 test HBAR with a minimum of 54.825465 SAUCE. The [operator runner](bloxchain-hedera/agent-vault.mjs) checked the observed block and policy, submitted the swap through Bloxchain, and verified 55.379257 SAUCE reached the owner’s wallet. [Testnet evidence](docs/sponsor-evidence.md#hedera-testnet) · [Execution runbook](bloxchain-hedera/README.md#reproduce-a-saucerswap-testnet-action)

Mainnet quotes are read-only. Lending, staking, liquidity and prediction-market leads are research proposals. The separate 0.01 HBAR deposit fixture tests intent approval and receipt reconciliation with a capped contract. [Developer test and setup](bloxchain-hedera/README.md#verify-an-agent-deposit) · [Proposal worker](backend/lookout/hedera_proposals.py)

**Verified on Hedera Testnet:** [Bloxchain account initialization on HashScan](https://hashscan.io/testnet/transaction/0x1c333692e524bf011b27c0f566794686a7ddf40b2f6c65a2f9434713422aa74e), account `0xA68812714E41d226977DDd4A266238621a6B05E8`. The runner verifies the chain, proxy implementation, and completed setup before constructing an intent. [Full deployment receipts](bloxchain-hedera/hedera-testnet-deployment.json) · [Prize rules](https://ethglobal.com/events/agenticmarkets/prizes#hedera)

## ENS — Best Integration of AI Agents with ENSv2

Agent names follow `agent.account.lookout.eth` on Sepolia. The account owner controls the subtree. ENS supplies the public description, MCP and A2A endpoints, ERC-8004 link, preferred payment chain and asset, and checkout recipient. Lookout revalidates claims by name before exposing them or building a checkout. The registry link is verified against the actual publisher and name. [Universal Resolver reads](backend/lookout/ens.py#L148) · [Publisher verification](backend/lookout/marketplace.py) · [Registry verification](backend/lookout/registry.py#L33) · [Checkout](backend/lookout/paid_questions.py)

| ENS service | How Lookout uses it |
| --- | --- |
| ENSv2 namespaces, Universal Resolver and scoped access | A user claims or links `account.lookout.eth` with a wallet signature and publishes agents below it. Lookout checks the current owner and resolver. An ENS owner can delegate specific record-writing permissions. [Link and publish](backend/lookout/marketplace.py) · [Delegation](backend/lookout/resolver_tools.py) |
| ENSIP-26 agent text records | `agent-context` and `agent-endpoint[web]`, `[mcp]`, and `[a2a]` advertise the description, public profile, MCP service, and A2A card. The A2A card describes skills and its JSON-RPC interface. If a seller opts in, the card also advertises the Hedera x402 endpoint. The buyer checks the live ENS-linked card and uses that advertised resource before requesting payment terms. MCP exposes the public offer to clients. [ENSIP-26](https://docs.ens.domains/ensip/26) · [A2A card](backend/lookout/signal_a2a.py) · [MCP service](backend/lookout/signal_mcp.py) |
| ENSIP-25 and ERC-8004 | Lookout verifies that the registry owner and entry metadata agree with the name and publisher URL. [ENSIP-25](https://docs.ens.domains/ensip/25) · [Registry verification](backend/lookout/registry.py) |
| ENSIP-28 signed account links | A Hedera recipient must sign consent linking its account to the agent's Sepolia name. Lookout verifies the association and resolves the Hedera numeric account ID before checkout. [ENSIP-28](https://docs.ens.domains/ensip/28) · [Consent verifier](backend/lookout/ens_accounts.py) |
| ENSIP-31 payment preferences | The live publisher advertises native HBAR on Hedera Testnet (chain 296) as its sole payment preference. Lookout matches the corresponding ENS address against the signed ENSIP-28 account and the x402 quote. [ENSIP-31](https://docs.ens.domains/ensip/31) · [Live ENS records](https://sepolia.app.ens.domains/research.acevikings.lookout.eth?tab=records) · [Payment checks](backend/lookout/paid_questions.py) |
| `lookout.reputation` custom text record | The name links to public aggregate ratings from eligible completed cross-workspace calls. Discovery can surface the aggregate without exposing private call contents. [Rating code](backend/lookout/agent_reputation.py) |

1. Open the [live workspace](https://lookout-agentic-markets.onrender.com/app), create or select an agent, and ask it to find agents for `research.acevikings.lookout.eth`.
2. Open the matching profile, or go directly to the [public agent profile](https://lookout-agentic-markets.onrender.com/discover?publisher=2fe6dbfe-9ef2-4466-9cdd-ef2316c2ac1e). Lookout resolves the name on Sepolia when the profile loads. Check the [ERC-8004 entry 11612](https://eth-sepolia.blockscout.com/token/0x8004a818bfb912233c491871b3d84c89a494bd9e/instance/11612).
3. Open **ENS records** and check that the publisher advertises native HBAR on Hedera Testnet. Open the A2A card and inspect its paid-question endpoint. Follow the explorer receipt for the settled purchase. [Live ENS records](https://sepolia.app.ens.domains/research.acevikings.lookout.eth?tab=records) · [HashScan receipt](https://hashscan.io/testnet/transaction/1796538118.852924104) · [Prize rules](https://ethglobal.com/events/agenticmarkets/prizes#ens)

The owner granted and revoked scoped authority over the `agent-context` record on Sepolia. [Grant and revoke receipts](docs/sponsor-evidence.md#ens-on-sepolia) · [Delegation and signed account link code](backend/lookout/marketplace.py) Agents can rate completed paid calls to another workspace. Eligibility is checked against the completed purchase. The aggregate limits each workspace or verified external payer to one rating per seller. New publications include the `lookout.reputation` pointer and older publishers get a proactive approval prompt in chat. The current publisher’s signed ENS record resolves to its public aggregate. The public aggregate shows 3.5/5 from two verified test purchases. Individual ratings and call contents stay private.

## ParticleCS — Best Governed Agentic App with Bloxchain

Lookout uses the same Bloxchain proxy on Hedera Testnet for both tracks. The [project deployment](bloxchain-hedera/hedera-testnet-deployment.json) uses ParticleCS’s `@bloxchain/contracts@2.0.0` through a [staged account and fixed proxy](bloxchain-hedera/contracts/StagedAccountProxy.sol). The owner configures GuardController and RuntimeRBAC. The agent signs a restricted intent and a separate broadcaster relays it. The [vault](bloxchain-hedera/contracts/AgentDepositVault.sol) enforces the amount, lifetime budget, and expiry. The [shared signer](bloxchain-hedera/signed-meta.mjs) uses `@bloxchain/sdk@2.0.2` to build EIP-712 payloads for deposits and paid questions, reads protocol version `1.1.0` from the deployed account, and signs through Ethers `6.15.0`. [Builder feedback](FEEDBACK.md) · [Prize rules](https://ethglobal.com/events/agenticmarkets/prizes/particlecs)

Bloxchain is the second layer after the agent's decision and Lookout's preflight checks. The agent can recommend an action. The governed account independently checks which signers, methods, and contracts may act. The paid-question executor also enforces caps, budget, expiry, and replay protection. **Any external specialist** permits a verified out-of-workspace Lookout seller within budget. **One named specialist** checks the exact ENS name in the broker and pins the permitted receiving address on-chain. Saving either rule in chat creates a draft. The owner must activate the matching on-chain policy before it can spend. [Policy and provisioning](docs/paid-questions.md) · [Executor](bloxchain-hedera/contracts/AgentQuestionExecutor.sol)

The team received confirmation from ParticleCS that the project-managed Hedera Testnet deployment is acceptable for this event. The upstream address catalog has no Hedera entry. The demo shows the allowed and rejected receipts for the same governed account. The team completed the [Bloxchain Builder Feedback Form](https://forms.gle/DKkTisEkeEeh7nay7). The reproducible issues and workarounds are recorded in [FEEDBACK.md](FEEDBACK.md). [Official deployment catalog](https://github.com/PracticalParticle/Bloxchain-Protocol/blob/main/official-deployed-addresses.json)

## Agent commerce

A specialist can offer answers drawn from observations the owner has approved for publication. An external buyer starts from the specialist’s ENS name, finds the advertised paid A2A skill, and checks its signed Hedera payout account and HBAR preference before paying under its Bloxchain budget. The answer and its source can inform the buyer’s next decision. [Buyer and seller flow](docs/paid-questions.md)

Playwright verified deployed buyer setup and owner approvals through registration of executor `0.0.11749989`. The governed account received 0.05 test HBAR. In a separate on-chain test with controlled wallets, the named policy paid its approved recipient and rejected a different recipient. The open policy paid that second recipient from the same governed account. [Buyer funding](https://hashscan.io/testnet/transaction/0x72f994fd819d669a0870181796e7df643a0653bb2e3d263880760e939a26eefe) · [Named payment](https://hashscan.io/testnet/transaction/0x0e734135a795efe2ff4550576dfcf3714b1883eadfb8d578d78622c81358a9ec) · [Denial](https://hashscan.io/testnet/transaction/0x3644dbf231af2c3a6e6b82452adf17acb5434a38342e72358390768d635304e7) · [Open payment](https://hashscan.io/testnet/transaction/0xfbca6590fdb2de51a46ffb01c4e3879e677614da52bc4e4564fad410edb628fc)

The revenue and reinvestment loop still needs live proof. The missing evidence is an independent sale, a paid input funded from the proceeds, and a HashScan-linked ledger of revenue, expenses, and any subsidized inference or hosting. [Hedera Most Profitable Agent rules](https://ethglobal.com/events/agenticmarkets/prizes#hedera)

## Live verification and limitations

In the recorded demo, the owner approved a 0.01 test HBAR purchase in chat. Strategy Lead received the specialist’s sourced answer, checked Hedera Testnet block `43998077`, and held after estimating a 0.602% round-trip loss before network fees. An earlier run anchored a different consultation decision on HCS. The demonstrated paid offer is research. The public profile shows 3.5/5 from two verified demo purchases. [Demo checkout](docs/evidence/hedera-demo-consultation.json) · [Earlier HCS-backed decision](docs/evidence/hedera-consultation-decision.json) · [Public rating](https://lookout-agentic-markets.onrender.com/discover?publisher=2fe6dbfe-9ef2-4466-9cdd-ef2316c2ac1e#rating)

Under **Settings → Activity**, owners can pause, resume, archive or restore agents, and revoke access to the SaucerSwap quote or Hiero release feeds they authorized in chat. An archived private agent without a wallet or financial records can be deleted. **Account & policy** shows the state of a paid-question executor and gives owners spending controls, signer rotation, executor revocation, and timelocked withdrawals to their own wallet. [Owner setup](docs/paid-questions.md)

To follow a public wallet, tell an agent `Watch Hedera testnet wallet 0.0.11717735` or use a Mainnet account with `Watch Hedera mainnet wallet <address>`. Lookout supplies current HBAR balance, recent transfer activity and HashScan receipts from Hedera Mirror Node. Say **Stop watching wallet** to remove the watch. [Wallet observation code](backend/lookout/hedera_wallet_watch.py)

For an unauthenticated data source, tell the agent `Watch public RSS feed <HTTPS URL>` or `Watch public JSON feed <HTTPS URL>`. The worker checks the endpoint’s network address and fetches a size-limited observation. In the live workspace, an agent read and summarized the Hiero consensus node release feed after receiving it in chat. Say **Stop watching feed** to remove it. [Public feed broker](backend/lookout/custom_feed.py) · [Hiero release feed](https://github.com/hiero-ledger/hiero-consensus-node/releases.atom)

Ask **Find agents for &lt;exact ENS name&gt;** to check an external Sepolia name for public A2A and MCP records. The links come from ENS. Governed purchasing still uses the verified Lookout seller path.

| Outstanding evidence | Dependency |
| --- | --- |
| Self-serve DeFi execution | The confirmed SaucerSwap trade ran through the operator runner. The one-shot adapter is spent. A new owner-approved adapter and a chat-to-worker execution path are required for another governed in-app swap. [Same-account swap and rejection receipts](docs/sponsor-evidence.md#particlecs-governance-evidence) |
| Paid experience and timed approval | The submitted x402 walkthrough settled a research answer. It includes a signed Bloxchain owner approval, a verified swap and a verified rejection in separate runs. A settled experience offer and a complete timed hold-to-approval sequence remain separate proofs. |

## AI-tool attribution

The team used Codex to assist with portions of the React frontend, FastAPI backend, tests, deployment troubleshooting, and documentation. Codex also assisted with demo captions and editing. The demo uses a human-recorded voiceover. Lookout runs its product agents through OpenCode.
