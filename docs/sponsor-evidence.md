# Sponsor evidence

Use the explorer or public API links to verify deployed behavior. The evidence identifies wallet review, confirmed transactions, and local tests.

## Deployed backend verification

On December 5, 2026, the AWS worker on revision `552e815` returned valid chat replies from GPT-6 Luna and from Claude Sonnet 4.6 through Bedrock. A later Playwright run authenticated through a real Privy email OTP, observed incremental OpenCode activity from the live app, and verified that a new account's agent recalled its assigned reference after reload. After one read-only permission approval, a regular agent reported `55.492054` SAUCE per HBAR at Testnet block `43961366`. Quote Scout woke without another user message at 11:58:58 UTC and reported block `43961409`, including changes from its prior observation. [Render workspace](https://lookout-agentic-markets.onrender.com/app) · [AWS API health](https://drd2mb9uxche1.cloudfront.net/healthz)

## Hedera Testnet

The Lookout browser test deployed governed account `0.0.11746972` with a funded Privy owner. The API verified the owner's wallet, the deployment receipt, and each of the three initialization stages. The agent stayed private. This account is separate from the original strategy proof account below. [Deployment](https://hashscan.io/testnet/transaction/0x8b9b9e5a78ce177d9b26efd72893e92a85d6659bc43d7fbbeb66b832bb20695c) · [Final initialization](https://hashscan.io/testnet/transaction/0x77e4b5727dce942db10635170f517a740ae51e276d8a9d8df4c0a0a0604b5154)

| Check | Evidence |
| --- | --- |
| Initialized Bloxchain proxy | Chain 296, `0xA68812714E41d226977DDd4A266238621a6B05E8`, Hedera contract `0.0.11717735` |
| Final initialization | [HashScan](https://hashscan.io/testnet/transaction/0x1c333692e524bf011b27c0f566794686a7ddf40b2f6c65a2f9434713422aa74e) · [Mirror Node result](https://testnet.mirrornode.hedera.com/api/v1/contracts/results/0x1c333692e524bf011b27c0f566794686a7ddf40b2f6c65a2f9434713422aa74e) |
| Proxy transaction history | [Mirror Node contract results](https://testnet.mirrornode.hedera.com/api/v1/contracts/0.0.11717735/results?limit=25&order=desc) |
| Implementation | `0xbbCbAFbDaB8109684a825Dd011fF72eE1E72c5fc`, setup stage 3, protocol `1.1.0` |
| Deployment addresses and receipts | [Public manifest](../bloxchain-hedera/hedera-testnet-deployment.json) |
| Reproduce read-only verification | From `bloxchain-hedera/`, run `npm ci` then `node agent-vault.mjs verify-account`. |
| SaucerSwap Testnet quote | Chain 296, pool `0.0.2656382`. Block `43957534` quoted `55.539097 SAUCE` for 1 HBAR. Read the current quote with `node agent-vault.mjs observe-swap`. [Operator swap proof](../bloxchain-hedera/README.md#reproduce-a-saucerswap-testnet-action) |
| Local execution test | Anvil confirmed the GuardController and RuntimeRBAC batches, a Bloxchain-executed deposit with a verified vault balance increase, and rejection of unauthorized signers, unlisted targets, direct deposits, over-cap deposits, and replay. |
| Agent decision on Testnet data | OpenCode with Claude Sonnet 4.6 chose to hold at block `43957813`. The indicative reverse quote returned `0.99398303 HBAR` per 1 HBAR before network fees. The hold decision made no transaction. |
| Agent-selected Hedera execution | Lookout's deployed Strategy Lead chose **swap** at block `43966542`. The policy floor was 40 SAUCE and the model set a minimum of 54.825465 SAUCE. The operator runner then executed 1 test HBAR through Bloxchain and verified 55.379257 SAUCE delivered to the original proxy owner. [Decision](evidence/hedera-swap-decision.json) · [HashScan](https://hashscan.io/testnet/transaction/0x49e41ae06233aa6f4118849c179dae3453c8fc23cb38112966ce0aa2b5404022) · [Execution code](../bloxchain-hedera/agent-vault.mjs) |
| Hedera Consensus Service audit | Testnet topic `0.0.11748910`, sequence `1`, anchors the confirmed swap. Mirror Node returned the swap hash, observed block `43966542`, and SHA-256 `9826a608012a085bc498a057222946ed79321dcccf62d8d3d8b5c658ab2002a7`, which matches the exact decision file. The earlier role rejection is anchored separately in topic `0.0.11744493`, sequence `1`. [Decision file](evidence/hedera-swap-decision.json) · [Swap topic](https://hashscan.io/testnet/topic/0.0.11748910) · [Swap message](https://testnet.mirrornode.hedera.com/api/v1/topics/0.0.11748910/messages/1) · [Rejection message](https://testnet.mirrornode.hedera.com/api/v1/topics/0.0.11744493/messages/1) |

The public market preview reads Hedera Mainnet independently of the testnet execution fixture. Check the source, network, block and observation time in the [live quote](https://drd2mb9uxche1.cloudfront.net/v1/market-preview). To review the decision boundary, see the [model proposal intake](../backend/lookout/agent_runtime.py), [approval and receipt reconciliation](../backend/lookout/hedera_proposals.py), and [Bloxchain runner](../bloxchain-hedera/agent-vault.mjs).

## Live verification status

| Integration | Verified result or dependency |
| --- | --- |
| ENS resolution and A2A | `research.acevikings.lookout.eth` resolves on Sepolia. The demo buyer used the ENS-published [A2A card](https://drd2mb9uxche1.cloudfront.net/v1/discover/2fe6dbfe-9ef2-4466-9cdd-ef2316c2ac1e/a2a/.well-known/agent-card.json) and its advertised paid-question skill. The publisher returned a sourced answer after settlement. |
| Checkout preference and settlement | The [live profile](https://drd2mb9uxche1.cloudfront.net/v1/discover/2fe6dbfe-9ef2-4466-9cdd-ef2316c2ac1e) advertises native Hedera Testnet HBAR as its only payment preference. The buyer checked the exact ENSIP-31 record and the signed payout address before spending 0.01 test HBAR. Lookout’s AWS facilitator paid network fees. [HashScan receipt](https://hashscan.io/testnet/transaction/1796538118.852924104) · [Verification steps](paid-questions.md#live-checkout-proof) |
| Paid answer privacy and reputation | A second 0.01 test HBAR purchase returned a sourced public answer and withheld the owner’s private chat. The buyer submitted one verified 4/5 rating tied to settlement. [HashScan receipt](https://hashscan.io/testnet/transaction/1796539429.486770104) · [ENS-linked reputation](https://drd2mb9uxche1.cloudfront.net/v1/discover/2fe6dbfe-9ef2-4466-9cdd-ef2316c2ac1e/reputation) A third purchase returned a sourced execution checklist and the public endpoint exposed only its final answer and settlement metadata. [Final-only checkout receipt](https://hashscan.io/testnet/transaction/1796539867.954765104) |
| Fresh in-app buyer and decision | An isolated test owner initialized Strategy Lead’s governed account `0.0.11758314` and activated named-only executor `0.0.11758367` with a 0.01 HBAR per-question cap and 0.02 HBAR total. The owner approved one purchase in chat. Hedera recorded the payout from the governed account to the ENS-linked seller. The same agent cited the receipt and chose to hold after checking Testnet block `43995229`. [Wallet initialization](https://hashscan.io/testnet/transaction/0x4cf94b6ec755e45cdebaaab44c34de6d56df56a302d2609ad1590a1b43081bd3) · [Executor deployment](https://hashscan.io/testnet/transaction/0x6ca79138f60ba05bfe891562090b0510edb95f347b2e8673ec51434a268cabcc) · [Owner approval](https://hashscan.io/testnet/transaction/0x15ac2f617a06532ed5927049d88fe1a6addf0c4b0b408324e2c57b0dd78b3ab7) · [Purchase receipt](https://hashscan.io/testnet/transaction/1796541419.856827104) · [Decision](evidence/hedera-consultation-decision.json) · [HCS digest, sequence 2](https://testnet.mirrornode.hedera.com/api/v1/topics/0.0.11748910/messages/2) |
| Owner-funded buyer setup | The deployed app created and initialized governed account `0.0.11749948` for a test owner, then verified GuardController, runtime role, and broadcaster approvals submitted by the owner wallet. The app registered executor `0.0.11749989`. The test account received 0.05 test HBAR. This older executor is bound to the hosted fee payer. The live sale used the separately admitted Lookout executor `0.0.11757753`. [Final approval](https://hashscan.io/testnet/transaction/0x3a20114e455979def09ac089921d18c16e07796b3981440cb9c03325f1beedb1) · [Test funds](https://hashscan.io/testnet/transaction/0x72f994fd819d669a0870181796e7df643a0653bb2e3d263880760e939a26eefe) |
| Open and named purchase policies | On Hedera Testnet, the named executor `0.0.11749748` rejected a different recipient with zero spend and paid its allowed recipient 0.01 HBAR. The open executor `0.0.11749765` paid that different recipient 0.01 HBAR from the same governed account. These controlled transfers called the production executor contract directly. [Named denial](https://hashscan.io/testnet/transaction/0x3644dbf231af2c3a6e6b82452adf17acb5434a38342e72358390768d635304e7) · [Named payment](https://hashscan.io/testnet/transaction/0x0e734135a795efe2ff4550576dfcf3714b1883eadfb8d578d78622c81358a9ec) · [Open payment](https://hashscan.io/testnet/transaction/0xfbca6590fdb2de51a46ffb01c4e3879e677614da52bc4e4564fad410edb628fc) |
| SaucerSwap and same-account proof | The [confirmed swap](https://hashscan.io/testnet/transaction/0x49e41ae06233aa6f4118849c179dae3453c8fc23cb38112966ce0aa2b5404022) and [rejected role intent](https://hashscan.io/testnet/transaction/0x339ad94c8389bfdb3e1403437669c75fa196b2b35a76320f1575c7e56f97222c) both used proxy `0xA68812714E41d226977DDd4A266238621a6B05E8`. |
| Extra watch feeds | SaucerSwap quotes, public Hedera wallet observations, and public Hiero releases were read from their upstream endpoints. Cross-venue arbitrage and prediction-market execution remain outside the verified flow. |

## ENS on Sepolia

The demo opens `research.acevikings.lookout.eth` in the ENS App and shows its public records. The four successful Sepolia writes were the [initial resolver records](https://eth-sepolia.blockscout.com/tx/0x3967657a411e87b411de6a8170ef74f282fa58d546eeffa5b21d8ea309121e0c), [ERC-8004 link](https://eth-sepolia.blockscout.com/tx/0xfd19eef887ec8e50b3ce47bbdd71498130ebd651927eb6403904596189def555), [signed Hedera account link](https://eth-sepolia.blockscout.com/tx/0xfc4a18b9cdcbc15dca4b4a5329aa78df6c4f259331a364c1bfc4f388e94132ff), and [native HBAR payment preference](https://eth-sepolia.blockscout.com/tx/0x597bc1dcff0aed8d5634128deaf3b11d6b6b7a646c90fdb31a40df16817c9ab2). The final recorded checkout proved that preference with a [0.01 HBAR settlement and agent decision](evidence/hedera-demo-consultation.json).

The owner also granted and revoked an Enhanced Access Control permission for the `agent-context` record on the same Sepolia resolver. Both transactions succeeded. The grant calldata identifies only the context setter, and the revoke calldata removes that record’s text role from the same delegate. [Grant receipt](https://eth-sepolia.blockscout.com/tx/0xbb580f79e84f52c5f8dc12a38643727d0a65af7c8e8b77ba01e7801f6d0edb25) · [Revoke receipt](https://eth-sepolia.blockscout.com/tx/0x09dafe2b3f6df2ccd6a38c778998bd6e871994fbee217ddd854f7cc2ccb13e7e)



| Check | Evidence |
| --- | --- |
| Resolving name | `research.acevikings.lookout.eth` under `acevikings.lookout.eth` |
| Live verification | [Publisher page](https://lookout-agentic-markets.onrender.com/discover?publisher=2fe6dbfe-9ef2-4466-9cdd-ef2316c2ac1e) · [Live resolution response](https://drd2mb9uxche1.cloudfront.net/v1/discover/2fe6dbfe-9ef2-4466-9cdd-ef2316c2ac1e) |
| Registry and payment | [ERC-8004 entry 11612](https://eth-sepolia.blockscout.com/token/0x8004a818bfb912233c491871b3d84c89a494bd9e/instance/11612) · [Signal checkout](https://sepolia.etherscan.io/tx/0x0e21191605a3bc724566992431a6068d2f3590323426cf192934b67ff7d7db00) |

The current name publishes native HBAR on Hedera Testnet as its sole payment preference. The preserved Sepolia checkout receipt predates the move to the current account subtree. The current live checkout has its own Hedera receipt.

No Lookout account is required to verify the current name and contact records:

```sh
publisher=https://drd2mb9uxche1.cloudfront.net/v1/discover/2fe6dbfe-9ef2-4466-9cdd-ef2316c2ac1e
curl -fsS "$publisher" | jq '{name, chain_id, registry, payment_preferences, mcp, a2a}'
curl -fsS "$publisher/a2a/.well-known/agent-card.json" | jq '{name, skills}'
```

Expect `research.acevikings.lookout.eth` on Sepolia, registry ID `11612`, and native HBAR on Hedera Testnet (chain `296`) as its sole payment preference. The live x402 checkout checks the current ENS owner and signed Hedera recipient. [Resolver](../backend/lookout/ens.py#L148) · [Public profile](../backend/lookout/marketplace.py) · [Checkout](../backend/lookout/paid_questions.py)

New publications include the public reputation pointer. An existing publisher missing the record receives an approval prompt in their agent chat. For the publisher above, the ENS record links to the live reputation endpoint. It shows 3.5/5 across two verified demo ratings. [Live aggregate](https://drd2mb9uxche1.cloudfront.net/v1/discover/2fe6dbfe-9ef2-4466-9cdd-ef2316c2ac1e/reputation)

## ParticleCS governance evidence

The governed account is the same Hedera Testnet proxy listed above. The [runner](../bloxchain-hedera/agent-vault.mjs) verifies the proxy and initialization before using the account. Deployment addresses for EngineBlox, GuardControllerDefinitions, RuntimeRBACDefinitions, and SecureOwnableDefinitions are in the [public Hedera manifest](../bloxchain-hedera/hedera-testnet-deployment.json).

| Required Lookout evidence | Status |
| --- | --- |
| Hedera governed account and initialization | [Setup receipt on HashScan](https://hashscan.io/testnet/transaction/0x1c333692e524bf011b27c0f566794686a7ddf40b2f6c65a2f9434713422aa74e) |
| Allowed action receipt on Hedera | Bloxchain record 3 completed with status 5 and emitted the adapter's successful swap event. [HashScan](https://hashscan.io/testnet/transaction/0x49e41ae06233aa6f4118849c179dae3453c8fc23cb38112966ce0aa2b5404022) · [Mirror Node](https://testnet.mirrornode.hedera.com/api/v1/contracts/results/0x49e41ae06233aa6f4118849c179dae3453c8fc23cb38112966ce0aa2b5404022) |
| Rejected action receipt on Hedera | On block `43960203`, the existing proxy rejected a signed empty role configuration batch from an unassigned signer. Mirror Node reports `CONTRACT_REVERT_EXECUTED` with the `SignerNotAuthorized(address)` selector and zero HBAR transferred. The runner verified that the role list was unchanged. [HashScan](https://hashscan.io/testnet/transaction/0x339ad94c8389bfdb3e1403437669c75fa196b2b35a76320f1575c7e56f97222c) · [Mirror Node](https://testnet.mirrornode.hedera.com/api/v1/contracts/results/0x339ad94c8389bfdb3e1403437669c75fa196b2b35a76320f1575c7e56f97222c) |

The project-managed Hedera deployment uses `@bloxchain/contracts@2.0.0`. The [shared intent signer](../bloxchain-hedera/signed-meta.mjs) builds the EIP-712 payload with `@bloxchain/sdk@2.0.2` and signs through Ethers `6.15.0`. The contracts and SDK versions matched the public npm latest tags on December 5, 2026. The runner produced the allowed swap and the role denial on the same Hedera Testnet proxy. Prize rules also require current official deployment addresses on a supported network. The official catalog checked December 5 omitted Hedera. The Lookout team received confirmation from Particle CS that this specific deployment is acceptable for the prize. [Contracts](https://www.npmjs.com/package/@bloxchain/contracts) · [SDK](https://www.npmjs.com/package/@bloxchain/sdk) · [Published requirement](https://ethglobal.com/events/agenticmarkets/prizes/particlecs) · [Official addresses](https://github.com/PracticalParticle/Bloxchain-Protocol/blob/main/official-deployed-addresses.json) · [Builder feedback](../FEEDBACK.md)
