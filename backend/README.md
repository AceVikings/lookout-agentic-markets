# Lookout backend

FastAPI verifies Privy access tokens and scopes agents and runs to the authenticated Privy user. The initial agent evaluates an HBAR lending observation against a saved threshold. API requests queue observations for the worker. The first agent creates a stable sandbox record for its user. A lease serializes runs across that user’s agents. Each run executes the fixed evaluator in a fresh Docker container with no network access.

## Local setup

Use Python 3.12 or newer, uv, and a running Docker engine.

```bash
cd backend
cp .env.example .env
# Set PRIVY_APP_ID to the public Lookout app ID in .env.
uv sync --locked
docker build -f Dockerfile.sandbox -t lookout-agent:local .
uv run uvicorn lookout.api:app --host 127.0.0.1 --port 8000
```

In a second shell from backend, run `uv run python -m lookout.worker`. The API creates tables on startup. SQLite is the local default. The ORM also accepts a PostgreSQL URL using `postgresql+psycopg://`.

| Endpoint | Purpose |
| --- | --- |
| GET /healthz | Process health |
| GET /v1/me | Verify the Privy access token and return the user ID |
| POST /v1/agents | Save a named HBAR lending watch with a threshold in basis points |
| GET /v1/agents | List the signed-in user's watches |
| POST /v1/agents/{id}/runs | Queue a watch evaluation using a supplied observation |
| GET /v1/runs/{id} | Read the run status and result |
| POST /v1/agents/{id}/find-agents | Search published ENS profiles and post matches in the agent conversation |
| GET /v1/agents/{id}/execution | Read the agent account reference and latest policy draft |
| POST /v1/agents/{id}/policy-drafts | Record per-agent limits for later on-chain authorization |

Use the client-issued Privy access token as a Bearer token. An agent body is `{"name":"Market Watch","threshold_bps":400}`. A run body is `{"rate_bps":450,"source":"https://example.com/market"}`. Run submission requires an `Idempotency-Key` header. Repeat it with identical input to retrieve the same run.

Run `uv run python -m pytest -q` for the backend tests. The observation endpoint supports direct lending evaluations, while the deployed worker runs scheduled checks and managed OpenCode jobs. [Deployment](#deployment) · [Production verification](../docs/sponsor-evidence.md#deployed-backend-verification)

The policy draft endpoint records intent. It grants no signing or execution permission. Account references remain empty until provisioning is verified on-chain. See [governed account and policy setup](../docs/paid-questions.md#activate-a-buying-agents-policy).

The worker keeps each agent’s OpenCode session on a persistent volume. Chat and scheduled wakes resume that session. Local workers default to `.lookout/opencode`. Clearing saved notes starts a fresh usable OpenCode session. Owners can still read prior chat messages. Paid answers use a temporary fork of the seller’s session when one exists. The worker checks that the fork has no inherited private messages before passing the third-party question and the published material to OpenCode. Delegated one-off calls use only their scoped input.

## Hedera team and Telegram

`POST /v1/market-team` provisions one set of four agents for the signed-in workspace. The worker supplies the team with separately labeled, read-only block-pinned SaucerSwap V1 quotes from Hedera Mainnet and Testnet. A workspace owner can approve one supported testnet deposit at a time. An approval is bound to the verified Bloxchain account, vault, and signer. The worker reconciles an uncertain submission by reading its recorded hash for up to 24 hours. It verifies the Bloxchain operation and matching vault deposit events before reporting confirmation, and it never resubmits an uncertain transaction. A confirmed result links to HashScan.

For the bounded Hedera Testnet deposit, verify the governed account, adapter and signer using the [Bloxchain runner](../bloxchain-hedera/README.md). Configure the test credentials and manifest through your own secret store.

For a personal bot, open [BotFather](https://t.me/BotFather) in Telegram and send `/newbot`. In Lookout, enter the resulting token under **Settings → Notifications → Telegram** and select **Save bot**. The backend verifies the bot, encrypts the credential, and configures a separate webhook for that workspace. This uses the existing secret transport and storage keys and an HTTPS public API origin. Hosted operators can configure an optional shared bot with `LOOKOUT_TELEGRAM_BOT_TOKEN`.

In Lookout, open **Settings → Notifications → Telegram**, select **Connect Telegram**, open the private chat, and select **Start**. Return once Lookout shows **Connected**. With at least one agent in the workspace, select **Send test notification** and verify it arrives in the bot chat with the correct workspace link. The OpenCode agent can send a short finding with the underlying observation, its significance and a workspace link. The Telegram tool is available when the owner has connected a private chat. OpenCode can also save durable memory for future wakes. Lookout applies those actions after accepting the agent run. Transaction approvals happen in Lookout.

## Agent chat, memory, and scheduled checks

Create an agent with `{"name":"Research"}` and teach it through `POST /v1/agents/{id}/conversation` using `{"instruction":"…"}` and an idempotency key. The agent replies in chat after the worker processes the message. The agent’s private OpenCode session retains conversation context. Only explicit calls to its memory tool create saved notes for lasting goals, preferences, and useful evidence. Owners can read or clear those notes in Settings. The owner’s chat streams assistant replies and scoped tool calls. Third-party calls only receive the final reply and applicable settlement metadata.

Set `OPENCODE_RUNTIME_URL` and `OPENCODE_RUNTIME_TOKEN` on the API and worker to enable wakes. The worker sends a job to the configured HTTPS service with the agent ID, name, its own OpenCode session ID if available, newly unanswered messages, recent conversation, previously delivered clarifications, optional saved notes, and Lookout’s `system_prompt`. Pending messages remain pending across failed runs and are acknowledged only after a successful worker update. Use this prompt as trusted system context. The service returns a session ID, optional memory and watch summaries, and an optional ISO-8601 `next_check_at`. It must provide agent-scoped isolation and enforce connector permissions. The worker persists the next check with a per-user sandbox lease, discards stale replies after an instruction change, and backs off on failures. The default repeat-check floor is five minutes and can be configured with `AGENT_MIN_CHECK_SECONDS`. New instructions wake the agent immediately. A null next-check time leaves the agent idle until work arrives.

The AWS demo runs a pinned OpenCode CLI in the trusted worker. It uses GPT-6 Luna first and retries on the US Claude Sonnet 4.6 Bedrock profile when needed. A separate job directory and the agent’s persisted Lookout context preserve isolation and continuity across providers. The worker uses a two-model catalog and the host reserves swap space on encrypted EBS for OpenCode startup. The demo planner can reply in chat, ask for clarification, and look up published agents. The managed runtime exposes a scoped tool for optional memory updates. The worker applies those updates only after accepting the run. Live market monitoring and on-chain execution still require connector and transaction adapters. The deterministic sandbox supports legacy rate evaluations.

The OpenCode runtime can return an `update` with kind `progress` or `result` and one `request` for information or read-only access. The worker fetches SaucerSwap quotes for `market_data` and [Hiero consensus node releases](https://github.com/hiero-ledger/hiero-consensus-node/releases) for `public_rss`. A pending request pauses the workflow timer, and a response wakes that agent. **Allow for this step** grants access for one continuation. **Allow ongoing checks** grants the same read-only source to that agent's later wakes until the owner revokes it under **Settings → Activity**. Wallet authorization stays in Bloxchain.

## Deployment

Build the API and sandbox from the supplied Dockerfiles. Use a durable volume for the database and agent session state. Configure public origins and credentials through your own hosting provider. The local setup above describes the supported development entry points.

### Workspace secrets

Settings stores user-scoped credentials as encrypted, write-only values. The vault table shows keys with a fixed mask. The API returns only names and update dates with `Cache-Control: no-store`. Newly stored values are encrypted together with the workspace owner and key name. The API container holds the vault keys. OpenCode prompts, worker credentials, and sandbox jobs contain no vault values, and no connector currently consumes these saved credentials.

For local development, set `LOOKOUT_SECRETS_KEY` to a Fernet key in the backend environment. Generate a key with `uv run python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'` and keep it out of Git. Back up the key separately from the database.

For hosted builds, use an RSA transport key pair and supply the public key to the frontend with `VITE_SECRETS_TRANSPORT_PUBLIC_KEY`. Keep the corresponding private key in the API secret store. The API decrypts the transport envelope before encrypting the stored value with Fernet.
