import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { AbiCoder, Contract, Interface, JsonRpcProvider, Wallet, ZeroAddress, getAddress, id, verifyTypedData } from "ethers";
import { buildMetaTxTypedData, META_TX_TYPES } from "@bloxchain/sdk";

const input = JSON.parse(readFileSync(0, "utf8"));
const rpc = new JsonRpcProvider(process.env.HEDERA_RPC_URL, undefined, { batchMaxCount: 1 });
const abi = JSON.parse(readFileSync(new URL("node_modules/@bloxchain/contracts/abi/BasicAccount.abi.json", import.meta.url), "utf8")
    .replace(/"type":\s*"EngineBlox\.TxAction"/g, '"type":"uint8"'));
const account = new Contract(getAddress(input.account), abi, rpc);
const coder = AbiCoder.defaultAbiCoder();
const roleName = "LOOKOUT_PAID_QUESTION_AGENT";
const role = id(roleName);
const broadcasterRole = id("BROADCASTER_ROLE");
const ownerRole = id("OWNER_ROLE");
const nativeTransfer = id("__bloxchain_native_transfer__()").slice(0, 10);
const payment = new Interface(["function payQuestion(address,bytes32)"]).getFunction("payQuestion");
const broadcasterApproval = "updateBroadcasterApprovalWithMetaTx";
const handler = account.interface.getFunction("requestAndApproveExecution").selector;
const owner = getAddress(input.owner);
const signer = input.signer && getAddress(input.signer);
const executor = input.executor && getAddress(input.executor);
const replacementSigner = input.rotateTo && getAddress(input.rotateTo);
const action = (actionType, types, values) => ({ actionType, data: coder.encode(types, values) });
const permission = (target, method, index) => action(4, ["bytes32", "tuple(bytes4,uint16,bytes4[])"],
    [target, [method, 1 << index, [method]]]);
const output = (value) => console.log(JSON.stringify(value, (_key, data) => typeof data === "bigint" ? data.toString() : data));

async function pendingBroadcasterAddition(addresses) {
    const pendingIds = await account.getPendingTransactions.staticCall({ from: owner });
    const records = await Promise.all(pendingIds.map(tx => account.getTransaction.staticCall(tx, { from: owner })));
    const pending = records.find(record => record.params.operationType === id("BROADCASTER_UPDATE"));
    if (pending) {
        const [requested, replaced] = coder.decode(["address", "address"], pending.params.executionParams);
        assert(addresses.includes(getAddress(requested)), "Another broadcaster request is already pending");
        assert.equal(replaced, ZeroAddress);
        assert.equal(pending.params.requester, owner);
        assert.equal(pending.params.target, account.target);
    }
    return pending;
}

function walletCall(method, ...args) {
    return { to: account.target, data: account.interface.encodeFunctionData(method, args) };
}

async function ownerBroadcasterStep() {
    // Legacy accounts initialized with a different broadcaster. The owner can add itself using the delayed path.
    const pending = await pendingBroadcasterAddition([owner, executor].filter(Boolean));
    if (!pending) {
        return { kind: "OwnerBroadcaster", transaction: walletCall("updateBroadcasterRequest", owner, ZeroAddress) };
    }
    const block = await rpc.getBlock("latest");
    assert(block, "Could not read the Hedera block time");
    if (pending.releaseTime > BigInt(block.timestamp)) return { kind: "OwnerBroadcaster", readyAt: Number(pending.releaseTime) };
    return { kind: "OwnerBroadcaster", transaction: walletCall("updateBroadcasterDelayedApproval", pending.txId) };
}

async function outputTyped(kind, unsigned, chainId, ownerBroadcasts) {
    const meta = unsigned.toObject(true);
    const typed = buildMetaTxTypedData(meta, account.target, chainId, await account.protocolVersion());
    output({ kind, meta, typed: { ...typed, types: META_TX_TYPES }, ownerBroadcasts });
}

async function nextConfiguration() {
    if (replacementSigner) {
        const [oldAllowed, newAllowed] = await Promise.all([
            account.hasRole(role, signer), account.hasRole(role, replacementSigner),
        ]);
        if (newAllowed && !oldAllowed) return null;
        assert(oldAllowed && !newAllowed, "The registered signer has changed");
        return ["Role", [action(3, ["bytes32", "address"], [role, signer]),
            action(2, ["bytes32", "address"], [role, replacementSigner])]];
    }
    if (input.ownerWithdrawals) {
        const permissions = await account.getActiveRolePermissions.staticCall(ownerRole, { from: owner });
        const current = permissions.find(permission => permission.functionSelector === nativeTransfer);
        if ((Number(current?.grantedActionsBitmap || 0) & 7) === 7) return null;
        const enable = action(4, ["bytes32", "tuple(bytes4,uint16,bytes4[])"],
            [ownerRole, [nativeTransfer, Number(current?.grantedActionsBitmap || 0) | 7, [nativeTransfer]]]);
        return ["Role", current ? [action(5, ["bytes32", "bytes4"], [ownerRole, nativeTransfer]), enable] : [enable]];
    }
    const guards = await account.getFunctionWhitelistTargets.staticCall(payment.selector, { from: owner });
    if (!guards.includes(executor)) {
        const registration = guards.length ? [] : [action(2, ["string", "string", "uint8[]"],
            [payment.format("sighash"), "LOOKOUT_PAID_QUESTION", [3, 6]])];
        return ["Guard", [...registration, action(0, ["bytes4", "address"], [payment.selector, executor])]];
    }
    const supportedRoles = await account.getSupportedRoles.staticCall({ from: owner });
    if (!supportedRoles.includes(role)) {
        return ["Role", [action(0, ["string", "uint256"], [roleName, 1]), action(2, ["bytes32", "address"], [role, signer]),
            permission(role, handler, 3), permission(role, payment.selector, 3), permission(broadcasterRole, payment.selector, 6)]];
    }
    assert(await account.hasRole(role, signer), "The agent's delegated signing role is no longer active");
    return null;
}

try {
    const chainId = (await rpc.getNetwork()).chainId;
    assert.equal(chainId, 296n);
    assert.equal(await account.owner(), owner);
    const broadcasters = await account.getBroadcasters();
    const ownerBroadcasts = broadcasters.includes(owner);
    const hostedRelay = input.hostedRelay && broadcasters.includes(getAddress(input.hostedRelay));
    if (input.signature) {
        const { kind, meta, typed } = input.intent;
        const recovered = verifyTypedData(typed.domain, META_TX_TYPES, typed.message, input.signature);
        assert.equal(recovered, owner, "The governed account owner must sign the configuration");
        const methods = { Guard: "guardConfigBatchRequestAndApprove", Role: "roleConfigBatchRequestAndApprove",
            Broadcaster: broadcasterApproval };
        assert(Object.hasOwn(methods, kind));
        if (kind === "Broadcaster") {
            const pending = await pendingBroadcasterAddition([executor]);
            assert.equal(pending?.txId.toString(), String(meta.txRecord.txId));
        }
        const methodName = methods[kind];
        const signed = { ...meta, signature: input.signature };
        if (input.intent.ownerBroadcasts) {
            assert(ownerBroadcasts, "The owner is no longer a broadcaster");
            await account.getFunction(methodName).staticCall(signed, { from: owner });
            output({ walletTransaction: walletCall(methodName, signed) });
        } else {
            const broadcaster = new Wallet(process.env.LOOKOUT_HEDERA_BROADCASTER_KEY, rpc);
            assert(broadcasters.includes(broadcaster.address));
            const method = account.connect(broadcaster).getFunction(methodName);
            await method.staticCall(signed);
            const transaction = await method(signed);
            const receipt = await transaction.wait(1, 20_000);
            assert.equal(receipt?.status, 1);
            if (kind === "Broadcaster") assert((await account.getBroadcasters()).includes(executor));
            if (replacementSigner) {
                assert.equal(kind, "Role");
                assert(await account.hasRole(role, replacementSigner));
                assert(!await account.hasRole(role, signer));
            }
            output({ transaction: transaction.hash, ...(replacementSigner ? { rotated: true } : {}) });
        }
    } else {
        const configuration = await nextConfiguration();
        if (!configuration && replacementSigner) {
            output({ rotated: true });
        } else if (!configuration && input.ownerWithdrawals) {
            output({ enabled: true });
        } else if ((configuration || !broadcasters.includes(executor)) && !ownerBroadcasts && !hostedRelay) {
            output(await ownerBroadcasterStep());
        } else if (!configuration) {
            if (broadcasters.includes(executor)) {
                output({ rolesReady: true, broadcasterReady: true });
            } else {
                const pending = await pendingBroadcasterAddition([executor]);
                if (!pending) {
                    output({ transaction: { to: account.target, data: account.interface.encodeFunctionData("updateBroadcasterRequest", [executor, ZeroAddress]) } });
                } else {
                    const selector = account.interface.getFunction(broadcasterApproval).selector;
                    const params = await account.createMetaTxParams.staticCall(account.target, selector, 4, 300, 0, owner, { from: owner });
                    const unsigned = await account.generateUnsignedMetaTransactionForExisting.staticCall(pending.txId, params.toObject(), { from: owner });
                    await outputTyped("Broadcaster", unsigned, chainId, ownerBroadcasts);
                }
            }
        } else {
            const [kind, actions] = configuration;
            const method = account.interface.getFunction(`${kind.toLowerCase()}ConfigBatchRequestAndApprove`);
            const execute = account.interface.getFunction(`execute${kind}ConfigBatch`);
            const schema = await account.getFunctionSchema.staticCall(execute.selector, { from: owner });
            const params = await account.createMetaTxParams.staticCall(account.target, method.selector, 3, 300, 0, owner, { from: owner });
            const unsigned = await account.generateUnsignedMetaTransactionForNew.staticCall(owner, account.target, 0, 0,
                schema.operationType, execute.selector, coder.encode([execute.inputs[0]], [actions]), params.toObject(), { from: owner });
            await outputTyped(kind, unsigned, chainId, ownerBroadcasts);
        }
    }
} finally {
    await rpc.destroy();
}
