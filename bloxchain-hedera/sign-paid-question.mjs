import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { AbiCoder, Contract, Interface, JsonRpcProvider, Wallet, getAddress, id } from "ethers";
import { signedMeta } from "./signed-meta.mjs";

const provider = new JsonRpcProvider(process.env.HEDERA_RPC_URL, undefined, { batchMaxCount: 1 });
try {
    assert.equal((await provider.getNetwork()).chainId, 296n, "Only Hedera Testnet is supported");
    const { account, signer, executor, recipient, amount, questionId } = JSON.parse(readFileSync(0, "utf8"));
    const key = new Wallet(process.env.LOOKOUT_HEDERA_QUESTION_KEY);
    assert.equal(key.address, getAddress(signer), "The signer must match the assigned agent account");
    assert(/^[0-9a-f-]{36}$/.test(questionId) && BigInt(amount) > 0n);
    const abi = JSON.parse(readFileSync(new URL("node_modules/@bloxchain/contracts/abi/BasicAccount.abi.json", import.meta.url), "utf8")
        .replace(/"type":\s*"EngineBlox\.TxAction"/g, '"type":"uint8"'));
    const bloxchain = new Contract(getAddress(account), abi, provider);
    const method = bloxchain.interface.getFunction("requestAndApproveExecution");
    const action = new Interface(["function payQuestion(address recipient,bytes32 questionRef) payable"]).getFunction("payQuestion");
    const coder = AbiCoder.defaultAbiCoder();
    const args = coder.encode(["address", "bytes32"], [getAddress(recipient), id(questionId)]);
    const meta = await signedMeta(296n, bloxchain, key, method.selector, action.selector, getAddress(executor), BigInt(amount),
        160_000n, id("LOOKOUT_PAID_QUESTION"), args, 90);
    console.log(coder.encode([method.inputs[0]], [meta]));
} finally {
    await provider.destroy();
}
