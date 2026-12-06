# Bloxchain on Hedera Testnet

This deployment uses the upstream Bloxchain 2.0.0 libraries and account logic. The official factory initializes GuardController, RuntimeRBAC, and SecureOwnable in a single transaction. The staged account loads those same definitions in three transactions through a fixed-implementation proxy. Only the deployer can advance setup. The proxy rejects account calls and plain transfers until setup completes. The implementation is initialization-disabled and the finished proxy cannot repeat setup. The proxy is non-upgradeable and uses an immutable implementation address. Use the upstream account ABI explicitly when decoding calls.

This is a project-managed Hedera deployment of the upstream libraries. It is the governed account used by the Hedera runner and the basis of Lookout’s ParticleCS integration. See the [sponsor evidence](../docs/sponsor-evidence.md) for verification and receipt status.

The [public Hedera deployment manifest](hedera-testnet-deployment.json) records the initialized proxy, implementation, libraries, and HashScan transaction hashes. From this directory, run `npm ci` and `node agent-vault.mjs verify-account` to confirm the proxy and implementation on chain 296 without keys or a transaction.

Deposit and paid-question intents share an [SDK-backed signer](signed-meta.mjs). It reads the version of the verifying account and uses `@bloxchain/sdk@2.0.2` to construct the typed data. The SDK's `viem@2.52.0` peer is pinned in the lockfile. Ethers `6.15.0` interfaces with the relay and signs the SDK payload.

## Deploy on Hedera Testnet

1. Use Node.js 22. Run `npm ci` from this directory.
2. Copy `.env.example` to `.env`. Set `HEDERA_PRIVATE_KEY` to the hex private key of a dedicated ECDSA account funded with test HBAR. Budget about 100 test HBAR for a fresh deployment. Actual fees depend on the relay quote and Hedera execution. Set `BLOX_BROADCASTER` and `BLOX_RECOVERY` to two distinct EVM addresses, both different from the deployer. The deployer becomes the initial owner. The configured timelock is one day.
3. Run `npm run deploy`. The script checks chain ID 296 and estimates gas for every transaction before sending. It records contract addresses, transaction hashes, and gas used in `deployment-hedera-testnet.json`.
4. Use the proxy address with the upstream account ABI. The script verifies the owner, broadcaster, recovery address, timelock, and completion of all stages. Keep the proxy unfunded until setup completes. For a new deployment, pass `--deployment deployment-hedera-testnet.json` to the runner. By default, the runner uses the committed public Hedera manifest.

If setup stops, run the command again with the same `.env` and deployment JSON. It reuses the recorded contracts and resumes from the proxy’s on-chain `setupStage()`. Stage 3 means setup is complete.

## Verify locally

Start `anvil --hardfork cancun --gas-limit 15000000`, then run `npm run verify:local`. It deploys the libraries, implementation, and proxy. It also checks that an unrelated wallet cannot advance setup or request an ownership transfer, that account calls are blocked during setup, and that recovery can approve the ownership transfer only after the delay.

Local initialization measured 6,546,636 gas for GuardController, 1,248,389 for RuntimeRBAC, and 8,430,662 for SecureOwnable. These are Anvil measurements. The testnet script estimates gas again through the Hedera relay.

[Upstream Bloxchain contracts](https://github.com/PracticalParticle/Bloxchain-Protocol) · [Hedera Testnet faucet](https://portal.hedera.com/faucet)

## Verify an agent deposit

Use a dedicated test owner, broadcaster, and unfunded agent signer. The owner must match `owner()` on the prepared account. Set `TEST_BROADCASTER_PRIVATE_KEY` and `LOOKOUT_TEST_AGENT_PRIVATE_KEY` locally for the transaction harness. The agent signer cannot be the owner, broadcaster, or recovery wallet. The harness will fund the broadcaster and the Bloxchain account with a small amount of test HBAR if needed.

```sh
node --env-file=.env agent-vault.mjs prepare
node --env-file=.env agent-vault.mjs observe
node --env-file=.env agent-vault.mjs verify
node --env-file=.env agent-vault.mjs deposit --decision /path/to/decision.json
```

`observe` returns public chain inputs for a policy test. Give those inputs to your decision runtime and ask it to choose `hold` or `deposit` with a `reason` and `observedBlock`. The runner rejects stale observations and uses its fixed chain, target, method, and amount for any transaction. On a deposit it checks the terminal Bloxchain record and verifies that the vault received 0.01 HBAR. `verify` uses read-only calls to exercise the wrong signer, wrong target, direct call, and over-cap denials.

For a public rejection receipt on the verified fixture, run `node --env-file=.env agent-vault.mjs prove-rejection --broadcast-rejection`. This sends exactly one zero-value outer transaction from the configured broadcaster and uses test HBAR for fees. The intent is signed by an unfunded wallet with no role. The command requires the exact `SignerNotAuthorized` revert in simulation before broadcasting, prints the hash immediately, then checks the mined failed receipt and unchanged vault total. If interrupted after printing the hash, look it up before running the command again. On Anvil, use `prove-rejection --local`.

`node --env-file=.env agent-vault.mjs revoke` removes the signer from the test role and verifies that its next intent is rejected. Run this after the deposit if the fixture is disposable. The original owner can redeem from the vault.

Add `--local` to the runner commands to use Anvil after `npm run verify:local`. The local account’s owner is the recovery test wallet after the deployment check completes.

The testnet runner writes an ignored chain-296 manifest after verification. From `backend`, an operator can associate that fixture with one existing Lookout agent:

```sh
uv run python -m lookout.testnet_account --agent-id "$LOOKOUT_AGENT_ID" \
  --owner "$LOOKOUT_PRIVY_USER_ID" \
  --deployment ../bloxchain-hedera/deployment-agent-vault-296.json
```

The attachment is an operator action. It does not grant permissions, change on-chain ownership, or attach a signer to another agent. The workspace reads the association through the authenticated agent execution endpoint.

## Verify role administration rejection

Run `node agent-vault.mjs prove-role-rejection` for a read-only simulation on the existing Hedera Testnet proxy. Run `node --env-file=.env agent-vault.mjs prove-role-rejection --broadcast-rejection` to collect a mined receipt from the configured broadcaster. The intent is an empty role configuration batch signed by a throwaway account. The runner requires the exact signer rejection before sending, sends zero HBAR value, caps the fee at one test HBAR, and compares the roles before and after. If submission is interrupted, look up the hash in `deployment-role-rejection-296.json` before retrying. [Verified rejection receipt](https://hashscan.io/testnet/transaction/0x339ad94c8389bfdb3e1403437669c75fa196b2b35a76320f1575c7e56f97222c)

The rejection is recorded in the Lookout Testnet HCS topic `0.0.11744493` at sequence `1`. The message links the EVM receipt, contract, block, and revert data to the SHA-256 digest of that evidence. [Read the anchored message](https://testnet.mirrornode.hedera.com/api/v1/topics/0.0.11744493/messages/1)

## Reproduce a SaucerSwap Testnet action

The operator proof uses the existing Lookout proxy and [SaucerSwap V1 Testnet router](https://docs.saucerswap.finance/developers/contracts). It spends at most one test HBAR, one time, and sends the output to the proxy owner's wallet. The owner must associate that wallet with testnet SAUCE (`0.0.1183558`) before preparing the policy. This path runs from the repository and is separate from the workspace deposit flow.

```sh
# Read the real testnet market without keys.
node agent-vault.mjs observe-swap

# Use the configured owner, broadcaster, and unfunded agent signer.
# Set MINIMUM_SAUCE_RAW to the owner's policy floor in six-decimal token units.
node --env-file=.env agent-vault.mjs prepare-swap --minimum-sauce-raw "$MINIMUM_SAUCE_RAW"

# Pass a fresh observe-swap result to OpenCode with the user's strategy and policy.
# Save its JSON decision with action (swap or hold), reason, observedBlock, and
# minimumSauceRaw for a swap. The minimum must be a string in raw token units.
node --env-file=.env agent-vault.mjs verify-swap --decision /path/to/decision.json
node --env-file=.env agent-vault.mjs prove-swap-rejection --decision /path/to/decision.json --broadcast-rejection
node --env-file=.env agent-vault.mjs execute-swap --decision /path/to/decision.json --broadcast-swap
```

Fund the proxy with at least 1 test HBAR and keep the broadcaster funded for fees. Verification and submission require a quote at most two minutes old. Refresh the model decision if it expires between commands. The runner rejects a minimum below the owner's floor or more than 1% below the observed output. The rejection test simulates the otherwise valid intent with an unassigned signer, submits it, and checks that the swap remains unspent. The swap command verifies the terminal Bloxchain record and the adapter's swap event after settlement. If its submission is interrupted, reconcile the hash in `deployment-saucerswap-296-tx.json` on HashScan before retrying. [SaucerSwap swap semantics and token association](https://docs.saucerswap.finance/developers/v1/swap/swap-hbar-for-tokens)

### Anchor a confirmed swap in Hedera Consensus Service

Keep the exact decision file. The runner emits an `auditMessage` in its final JSON line after it verifies a successful swap. Submit only that object to a topic on Hedera Testnet using a funded operator authorized to submit to the topic. It contains the account, adapter, quote block, action hash, and SHA-256 of the exact decision file. Keep the source decision private unless it is cleared for disclosure. [Hedera Consensus Service](https://hedera.com/service/consensus-service/) · [Hedera SDK topic submission example](https://github.com/hedera-dev/tutorial-js-hello-future-world)

After submission, record the topic ID, message sequence, and submission transaction ID alongside the action. Read the message back from the Mirror Node and compare the decision digest and action hash. Use the same decision file for digest verification.

```sh
tail -n 1 swap-proof.log | jq -c .auditMessage
openssl dgst -sha256 /path/to/decision.json
curl -fsS "https://testnet.mirrornode.hedera.com/api/v1/topics/$TOPIC_ID/messages/$SEQUENCE" \
  | jq -j .message | openssl base64 -d -A | jq .
```
