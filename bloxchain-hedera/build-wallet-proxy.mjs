import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import solc from "solc";

const path = "contracts/StagedAccountProxy.sol";
const executorPath = "contracts/AgentQuestionExecutor.sol";
const input = {
    language: "Solidity",
    sources: Object.fromEntries([path, executorPath].map(path => [path, { content: readFileSync(new URL(path, import.meta.url), "utf8") }])),
    settings: {
        evmVersion: "cancun", viaIR: true, optimizer: { enabled: true, runs: 200 },
        outputSelection: { [path]: { StagedAccountProxy: ["evm.bytecode.object"] },
            [executorPath]: { AgentQuestionExecutor: ["evm.bytecode.object"] } },
    },
};
const output = JSON.parse(solc.compile(JSON.stringify(input), {
    import: (name) => {
        const path = name.startsWith("@") ? `node_modules/${name}` : name;
        return { contents: readFileSync(new URL(path, import.meta.url), "utf8") };
    },
}));
const errors = output.errors?.filter(({ severity }) => severity === "error") ?? [];
assert.equal(errors.length, 0, errors.map(({ formattedMessage }) => formattedMessage).join("\n"));
const deployment = JSON.parse(readFileSync(new URL("hedera-testnet-deployment.json", import.meta.url)));
const bytecode = output.contracts[path].StagedAccountProxy.evm.bytecode.object;
const executor = output.contracts[executorPath].AgentQuestionExecutor.evm.bytecode.object;
console.log(JSON.stringify({ bytecode, executor, implementation: deployment.addresses.StagedAccount, broadcaster: deployment.broadcaster }, null, 2));
