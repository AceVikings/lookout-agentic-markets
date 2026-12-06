# ParticleCS builder feedback

## Node 24 and tsx package exports

On Node `24.15.0` with `tsx@4.23.15` and `@bloxchain/sdk@2.0.2`, importing `getOfficialBasicMint` from a `.cts` script fails with `ERR_PACKAGE_PATH_NOT_EXPORTED`. The SDK export map exposes an `import` condition for its root and ABI subpaths. The same import worked in an ESM `.ts` script in a package with `"type": "module"` and in native Node ESM. Use ESM for SDK scripts. An explicit ESM example for `tsx` in the setup docs would make this easier to diagnose.

## RuntimeRBAC batching

The [Hedera runner](bloxchain-hedera/agent-vault.mjs) configures the target and function through a GuardController batch first. It then builds a RuntimeRBAC batch in dependency order: create the role, add the agent, and add the specific function permissions for the agent and broadcaster. Each action carries its own ABI-encoded payload. The owner signs the complete typed batch, the broadcaster simulates it, and the runner checks the terminal operation status after submission. Minting on Hedera also required staging GuardController, RuntimeRBAC, and SecureOwnable initialization across separate transactions to fit the relay’s transaction gas budget. The [deployment manifest](bloxchain-hedera/hedera-testnet-deployment.json) records each confirmed stage.

A complete example of a custom function allowlist followed by ordered role and relay permissions would help integrators reproduce the flow.
