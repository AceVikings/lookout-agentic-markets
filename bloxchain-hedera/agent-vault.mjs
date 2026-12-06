import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import {
    AbiCoder, Contract, ContractFactory, Interface, JsonRpcProvider, VoidSigner, Wallet, ZeroAddress,
    getAddress, id, keccak256, parseEther,
} from "ethers";
import solc from "solc";
import { signedMeta } from "./signed-meta.mjs";

const local = process.argv.includes("--local");
const chainId = local ? 31337n : 296n;
const provider = new JsonRpcProvider(
    local ? "http://127.0.0.1:8545" : process.env.HEDERA_RPC_URL || "https://testnet.hashio.io/api",
    undefined, { batchMaxCount: 1, cacheTimeout: -1 },
);
const deploymentIndex = process.argv.indexOf("--deployment");
const deploymentPath = deploymentIndex < 0
    ? new URL(local ? "deployment-local.json" : "hedera-testnet-deployment.json", import.meta.url)
    : process.argv[deploymentIndex + 1];
const vaultPath = process.env.LOOKOUT_HEDERA_VAULT_MANIFEST || new URL(`deployment-agent-vault-${chainId}.json`, import.meta.url);
const broadcastJournal = process.env.LOOKOUT_HEDERA_BROADCAST_JOURNAL;
const abiPath = new URL("node_modules/@bloxchain/contracts/abi/BasicAccount.abi.json", import.meta.url);
// solc emits library ABI enum names in the distributed ABI. The wire type is uint8.
const readAbi = (path) => JSON.parse(readFileSync(path, "utf8").replace(/"type":\s*"EngineBlox\.TxAction"/g, '"type":"uint8"'));
const coder = AbiCoder.defaultAbiCoder();
const ledgerEvents = new Interface(readAbi(new URL("node_modules/@bloxchain/contracts/abi/EngineBlox.abi.json", import.meta.url)));
const txAction = { sign: 3, execute: 6 };
const roleName = "LOOKOUT_TESTNET_AGENT";
const role = id(roleName);
const broadcasterRole = id("BROADCASTER_ROLE");
const depositedAmount = local ? parseEther("0.01") : 1_000_000n;
const operationName = "LOOKOUT_HBAR_DEPOSIT";

function compileContract(name) {
    const input = {
        language: "Solidity",
        sources: { [name]: { content: readFileSync(new URL(`contracts/${name}`, import.meta.url), "utf8") } },
        settings: {
            evmVersion: "cancun", optimizer: { enabled: true, runs: 200 },
            outputSelection: { "*": { "*": ["abi", "evm.bytecode.object"] } },
        },
    };
    const output = JSON.parse(solc.compile(JSON.stringify(input), {
        import: (path) => ({ contents: readFileSync(new URL(`node_modules/${path}`, import.meta.url), "utf8") }),
    }));
    const errors = (output.errors || []).filter(({ severity }) => severity === "error");
    assert.equal(errors.length, 0, errors.map(({ formattedMessage }) => formattedMessage).join("\n"));
    return output.contracts[name][name.replace(/\.sol$/, "")];
}

async function send(signer, tx, journal) {
    const estimate = await provider.estimateGas({ ...tx, from: signer.address });
    const paddedEstimate = estimate * 140n / 100n;
    const ceiling = 4_900_000n;
    const gasPrice = BigInt(await provider.send("eth_gasPrice", []));
    const available = await provider.getBalance(signer.address) - (tx.value || 0n);
    assert(gasPrice > 0n && available >= 21_000n * gasPrice, `Insufficient test funds for ${signer.address}`);
    const affordable = available / gasPrice;
    const gasLimit = [ceiling, affordable].reduce((limit, candidate) => candidate < limit ? candidate : limit, paddedEstimate);
    if (paddedEstimate > gasLimit) {
        // Public relays can overestimate; simulate the exact call at the cap before sending.
        await provider.call({ ...tx, from: signer.address, gasLimit });
    }
    const transaction = { ...tx, gasLimit, gasPrice, type: 0 };
    let response;
    if (journal) {
        const signed = await signer.signTransaction(await signer.populateTransaction(transaction));
        writeFileSync(journal, keccak256(signed) + "\n", { mode: 0o600, flag: "wx", flush: true });
        response = await provider.broadcastTransaction(signed);
    } else {
        response = await signer.sendTransaction(transaction);
    }
    const receipt = await response.wait();
    assert.equal(receipt.status, 1, "Outer transaction failed");
    return receipt;
}

async function submit(account, broadcaster, functionName, meta, status = 5n, journal = broadcastJournal) {
    const method = account.connect(broadcaster).getFunction(functionName);
    const tx = await method.populateTransaction(meta);
    await method.staticCall(meta);
    const receipt = await send(broadcaster, tx, functionName === "requestAndApproveExecution" ? journal : null);
    const terminal = receipt.logs.filter((log) => log.address === account.target).map((log) =>
        ledgerEvents.parseLog(log),
    ).find((log) => log?.name === "TransactionEvent" && log.args.status === status);
    assert(terminal, "No Bloxchain event with the expected terminal status");
    const recordId = terminal.args.txId;
    const record = await account.getTransaction(recordId);
    assert.equal(record.status, status, `Expected Bloxchain status ${status}, got ${record.status}`);
    assert.equal(record.params.requester, meta.txRecord.params.requester);
    console.log(`${functionName}: ${receipt.hash} (Bloxchain record ${recordId}, status ${record.status})`);
    return receipt;
}

function batchAction(actionType, type, values) {
    return { actionType, data: coder.encode(type, values) };
}

function permission(roleHash, selector, action) {
    return batchAction(4, ["bytes32", "tuple(bytes4,uint16,bytes4[])"], [
        roleHash, [selector, 1 << action, [selector]],
    ]);
}

async function configure(account, owner, broadcaster, name, executionName, actions) {
    const execution = account.interface.getFunction(executionName);
    const handler = account.interface.getFunction(name).selector;
    const schema = await account.getFunctionSchema(execution.selector);
    const data = coder.encode([execution.inputs[0]], [actions]);
    const meta = await signedMeta(chainId, account, owner, handler, execution.selector, account.target, 0n, 0n, schema.operationType, data);
    return submit(account, broadcaster, name, meta);
}

async function assertRevert(operation, signature, requireSelector = false) {
    const selector = id(signature).slice(0, 10);
    await assert.rejects(operation, (error) => error.code === "CALL_EXCEPTION" &&
        (error.data?.startsWith(selector) || (!requireSelector && !local && (!error.data || error.data === "0x"))));
}

const testnetSwapAmount = 100_000_000n;
const testnetSwapPath = [15058, 1183558].map((number) => `0x${number.toString(16).padStart(40, "0")}`);
const swapManifest = new URL("deployment-saucerswap-296.json", import.meta.url);
const swapJournal = new URL("deployment-saucerswap-296-tx.json", import.meta.url);
const testnetRouter = new Contract("0x0000000000000000000000000000000000004b40",
    ["function getAmountsOut(uint256,address[]) view returns (uint256[])"], provider);

async function swapQuote(block) {
    const amounts = await testnetRouter.getAmountsOut(testnetSwapAmount, testnetSwapPath, { blockTag: block.number });
    assert(amounts.length === 2 && amounts[0] === testnetSwapAmount && amounts[1] > 0n, "Invalid SaucerSwap quote");
    return amounts[1];
}

function option(name) {
    const index = process.argv.indexOf(name);
    assert(index >= 0 && process.argv[index + 1], `Pass ${name}`);
    return process.argv[index + 1];
}

function rawSauce(value) {
    assert(typeof value === "string" && /^[1-9]\d{0,18}$/.test(value), "Expected a positive raw SAUCE amount");
    return BigInt(value);
}

async function runSwapProof(command, account, owner, broadcaster, agent) {
    const proof = existsSync(swapManifest) ? JSON.parse(readFileSync(swapManifest, "utf8")) : null;
    const artifact = compileContract("AgentTestnetSwap.sol");
    const operation = "LOOKOUT_TESTNET_SWAP";
    const swapRole = id(operation);
    const selector = new Interface(artifact.abi).getFunction("swap").selector;
    const handler = account.interface.getFunction("requestAndApproveExecution").selector;
    const minimum = command === "prepare-swap" ? rawSauce(option("--minimum-sauce-raw")) : rawSauce(proof?.minimumSauce);
    if (proof) assert.deepEqual([proof.account, proof.signer, proof.recipient, proof.minimumSauce],
        [account.target, agent.address, owner.address, minimum.toString()]);
    if (command === "prepare-swap") {
        const mirror = "https://testnet.mirrornode.hedera.com/api/v1";
        const check = await fetch(`${mirror}/accounts/${owner.address}/tokens?token.id=0.0.1183558`,
            { signal: AbortSignal.timeout(10_000) });
        assert(check.ok && (await check.json()).tokens?.some((entry) => entry.token_id === "0.0.1183558"),
            "Associate the proxy owner's receiving wallet with testnet SAUCE before preparing the swap");
        assert(await swapQuote(await provider.getBlock("latest")) >= minimum, "The current quote is below the requested policy floor");
    }
    let target = proof?.target;
    if (!target) {
        const factory = new ContractFactory(artifact.abi, artifact.evm.bytecode.object, owner);
        const tx = await send(owner, await factory.getDeployTransaction(account.target, owner.address, minimum));
        target = tx.contractAddress;
        assert(target, "Swap adapter deployment did not create a contract");
        writeFileSync(swapManifest, JSON.stringify({
            account: account.target, signer: agent.address, recipient: owner.address,
            target, minimumSauce: minimum.toString(), deploymentTx: tx.hash,
        }, null, 2) + "\n", { flag: "wx" });
    }
    const swap = new Contract(getAddress(target), artifact.abi, provider);
    assert.equal(await swap.account(), account.target);
    assert.equal(await swap.recipient(), owner.address);
    assert.equal(await swap.minimumSauce(), minimum);
    assert.equal(await swap.spent(), false, "The one-shot swap policy has already been spent");
    const targets = await account.getFunctionWhitelistTargets(selector);
    if (command === "prepare-swap") {
        if (!targets.includes(swap.target)) {
            const actions = [];
            if (!(await account.getSupportedFunctions()).includes(selector)) {
                actions.push(batchAction(2, ["string", "string", "uint8[]"], [
                    "swap(uint256,uint256)", operation, [txAction.sign, txAction.execute],
                ]));
            }
            actions.push(batchAction(0, ["bytes4", "address"], [selector, swap.target]));
            await configure(account, owner, broadcaster, "guardConfigBatchRequestAndApprove", "executeGuardConfigBatch", actions);
        }
        if (!(await account.getSupportedRoles()).includes(swapRole)) {
            await configure(account, owner, broadcaster, "roleConfigBatchRequestAndApprove", "executeRoleConfigBatch", [
                batchAction(0, ["string", "uint256"], [operation, 1]),
                batchAction(2, ["bytes32", "address"], [swapRole, agent.address]),
                permission(swapRole, handler, txAction.sign),
                permission(swapRole, selector, txAction.sign),
                permission(broadcasterRole, selector, txAction.execute),
            ]);
        }
        assert(await account.hasRole(swapRole, agent.address), "The swap role belongs to a different signer");
        console.log(`Prepared one-shot swap adapter ${swap.target}. Fund the governed account with at least 1 test HBAR.`);
        return;
    }
    assert(targets.includes(swap.target) && await account.hasRole(swapRole, agent.address), "The swap policy is inactive");
    const decisionBytes = readFileSync(option("--decision"));
    const decision = JSON.parse(decisionBytes.toString("utf8"));
    assert(["swap", "hold"].includes(decision.action), "Expected a swap or hold decision");
    assert(typeof decision.reason === "string" && decision.reason.trim() && decision.reason.length <= 1000,
        "Include a concise decision reason");
    if (decision.action === "hold") {
        console.log("Agent chose to hold");
        return;
    }
    assert(Number.isSafeInteger(decision.observedBlock) && decision.observedBlock > 0, "Invalid quote block");
    const [observed, head] = await Promise.all([provider.getBlock(decision.observedBlock), provider.getBlock("latest")]);
    assert(observed && observed.number <= head.number && head.timestamp - observed.timestamp <= 120, "The decision quote expired");
    assert(BigInt(head.timestamp) < await swap.expiresAt(), "The swap policy expired");
    const quoted = await swapQuote(observed);
    const floor = rawSauce(decision.minimumSauceRaw);
    assert(floor >= minimum && floor * 100n >= quoted * 99n && floor <= quoted, "The decision violates the swap price bounds");
    const args = coder.encode(["uint256", "uint256"], [floor, head.timestamp + 90]);
    // Exercise the adapter through Bloxchain so Hedera supplies the governed contract as the caller.
    const signed = (signer) =>
        signedMeta(chainId, account, signer, handler, selector, swap.target, testnetSwapAmount, 1_200_000n, id(operation), args, 90);
    const request = account.connect(broadcaster).requestAndApproveExecution;
    const unauthorized = await signed(Wallet.createRandom());
    await assertRevert(request.staticCall(unauthorized), "SignerNotAuthorized(address)", true);
    const intent = await signed(agent);
    await request.staticCall(intent);
    if (command === "prove-swap-rejection") {
        assert(process.argv.includes("--broadcast-rejection"), "Pass --broadcast-rejection to spend test HBAR on the rejection fee");
        await proveRejection(account, broadcaster, unauthorized, swap.spent, { swapAdapter: swap.target });
        return;
    }
    if (command === "verify-swap") {
        console.log(`Verified allowed swap and unauthorized signer denial at block ${head.number}`);
        return;
    }
    assert(process.argv.includes("--broadcast-swap"), "Pass --broadcast-swap to spend 1 test HBAR");
    assert(!existsSync(swapJournal), "A swap was already signed. Reconcile the journal hash before retrying.");
    const receipt = await submit(account, broadcaster, "requestAndApproveExecution", intent, 5n, swapJournal);
    const result = receipt.logs.filter((log) => log.address === swap.target)
        .map((log) => swap.interface.parseLog(log)).find((log) => log?.name === "Swapped");
    assert(result && result.args.recipient === owner.address && result.args.inputTinybar === testnetSwapAmount &&
        result.args.outputSauce >= floor && await swap.spent(), "Missing verified swap result");
    const auditMessage = {
        schema: "lookout.hedera.swap.v1",
        chainId: Number(chainId),
        account: account.target,
        adapter: swap.target,
        observedBlock: observed.number,
        actionTx: receipt.hash,
        decisionSha256: createHash("sha256").update(decisionBytes).digest("hex"),
    };
    console.log(JSON.stringify({ tx: receipt.hash, observedBlock: observed.number, reason: decision.reason,
        recipient: owner.address, inputTinybar: testnetSwapAmount.toString(), outputSauce: result.args.outputSauce.toString(), auditMessage }));
}

async function verifyQuestionPolicyLocally(account, owner, broadcaster, agent, anyExternal) {
    const recipient = await provider.getSigner(3);
    const outsider = await provider.getSigner(4);
    const payee = anyExternal ? outsider : recipient;
    const artifact = compileContract("AgentQuestionExecutor.sol");
    const factory = new ContractFactory(artifact.abi, artifact.evm.bytecode.object, owner);
    const amount = parseEther("0.01");
    const now = (await provider.getBlock("latest")).timestamp;
    const executor = await factory.deploy(account.target, broadcaster.address, anyExternal ? ZeroAddress : recipient.address,
        amount, amount, now + 172800);
    await executor.waitForDeployment();
    const operation = "LOOKOUT_PAID_QUESTION";
    const selector = executor.interface.getFunction("payQuestion").selector;
    const method = account.interface.getFunction("requestAndApproveExecution");
    await configure(account, owner, broadcaster, "guardConfigBatchRequestAndApprove", "executeGuardConfigBatch", [
        batchAction(2, ["string", "string", "uint8[]"], ["payQuestion(address,bytes32)", operation, [txAction.sign, txAction.execute]]),
        batchAction(0, ["bytes4", "address"], [selector, executor.target]),
    ]);
    await configure(account, owner, broadcaster, "roleConfigBatchRequestAndApprove", "executeRoleConfigBatch", [
        batchAction(0, ["string", "uint256"], [roleName, 1]),
        batchAction(2, ["bytes32", "address"], [role, agent.address]),
        permission(role, method.selector, txAction.sign),
        permission(role, selector, txAction.sign),
        permission(broadcasterRole, selector, txAction.execute),
    ]);
    const request = account.updateBroadcasterRequest;
    const updateId = await request.staticCall(executor.target, ZeroAddress);
    await send(owner, await request.populateTransaction(executor.target, ZeroAddress));
    await provider.send("evm_increaseTime", [86_401]);
    await provider.send("evm_mine", []);
    await send(owner, await account.updateBroadcasterDelayedApproval.populateTransaction(updateId));
    await send(owner, { to: account.target, value: parseEther("0.04") });
    const execute = executor.connect(broadcaster).executeTransfer;
    async function authorize(to, value, question) {
        const data = coder.encode(["address", "bytes32"], [to, id(question)]);
        const meta = await signedMeta(chainId, account, agent, method.selector, selector, executor.target, value, 160_000n, id(operation), data);
        return coder.encode([method.inputs[0]], [meta]);
    }
    if (!anyExternal) {
        const denied = await authorize(outsider.address, amount, "wrong-seller");
        await assertRevert(execute.staticCall(account.target, ZeroAddress, outsider.address, amount, denied), "PaymentFailed()");
        assert.equal(await executor.spent(), 0n);
    }
    const oversized = await authorize(payee.address, amount * 2n, "over-limit");
    await assertRevert(execute.staticCall(account.target, ZeroAddress, payee.address, amount * 2n, oversized), "PaymentFailed()");
    const authorized = await authorize(payee.address, amount, "approved-question");
    const substituted = anyExternal ? recipient : outsider;
    await assertRevert(execute.staticCall(account.target, ZeroAddress, substituted.address, amount, authorized), "InvalidAuthorization()");
    const before = await provider.getBalance(payee.address);
    const receipt = await send(broadcaster, await execute.populateTransaction(account.target, ZeroAddress, payee.address, amount, authorized));
    assert.equal(await provider.getBalance(payee.address), before + amount);
    assert.equal(await executor.spent(), amount);
    await assertRevert(execute.staticCall(account.target, ZeroAddress, payee.address, amount, authorized), "InvalidAuthorization()");
    const budgetSpent = await authorize(payee.address, amount, "budget-exhausted");
    await assertRevert(execute.staticCall(account.target, ZeroAddress, payee.address, amount, budgetSpent), "PaymentFailed()");
    console.log(JSON.stringify({ chainId: Number(chainId), scope: anyExternal ? "any_external" : "specific_external",
        localSettlement: receipt.hash, wrongRecipientDenied: !anyExternal, capBudgetAndReplayDenied: true }));
}

async function proveRejection(account, broadcaster, rejectedIntent, readState, evidence,
    functionName = "requestAndApproveExecution", rejectionJournal = null) {
    const method = account.connect(broadcaster).getFunction(functionName);
    const reason = "SignerNotAuthorized(address)";
    await assertRevert(method.staticCall(rejectedIntent), reason, true);
    const before = await readState();
    const request = {
        ...await method.populateTransaction(rejectedIntent),
        gasLimit: 300_000n,
    };
    let transaction;
    if (rejectionJournal) {
        const gasPrice = BigInt(await provider.send("eth_gasPrice", []));
        assert(gasPrice * request.gasLimit <= parseEther("1"), "The rejection fee ceiling is 1 test HBAR");
        const raw = await broadcaster.signTransaction(await broadcaster.populateTransaction({
            ...request, value: 0n, type: 0, gasPrice,
        }));
        const hash = keccak256(raw);
        writeFileSync(rejectionJournal, hash + "\n", { mode: 0o600, flag: "wx", flush: true });
        console.log(`Signed rejection proof: ${hash}`);
        transaction = await provider.broadcastTransaction(raw);
    } else {
        transaction = await broadcaster.sendTransaction(request);
    }
    // Print the hash before waiting so an interrupted RPC cannot hide a submitted test.
    console.log(`Rejected-action test submitted: ${transaction.hash}`);
    await transaction.wait(1, 60_000).catch((error) => {
        if (error.code !== "CALL_EXCEPTION" || error.receipt?.status !== 0) throw error;
    });
    const receipt = await provider.getTransactionReceipt(transaction.hash);
    assert(receipt?.to && getAddress(receipt.to) === account.target && receipt.status === 0,
        "Expected a mined rejection from the governed account");
    assert.equal(await readState(), before, "The denied request changed the governed target");
    console.log(JSON.stringify({
        chainId: Number(chainId), account: account.target, ...evidence,
        rejectedTx: receipt.hash, block: receipt.blockNumber, reason, receiptStatus: receipt.status,
    }));
}

async function proveRoleRejection(account, deployment) {
    assert(!local && !broadcastJournal && deploymentIndex < 0, "Use the existing Lookout Hedera Testnet proxy");
    const broadcast = process.argv.includes("--broadcast-rejection");
    const broadcaster = broadcast ? new Wallet(process.env.TEST_BROADCASTER_PRIVATE_KEY, provider)
        : new VoidSigner(deployment.broadcaster, provider);
    assert((await account.getBroadcasters()).includes(broadcaster.address), "Wrong broadcaster");
    const signer = Wallet.createRandom();
    const method = account.interface.getFunction("roleConfigBatchRequestAndApprove");
    const execution = account.interface.getFunction("executeRoleConfigBatch");
    const reader = account.connect(new VoidSigner(await account.owner(), provider));
    const schema = await reader.getFunctionSchema(execution.selector);
    // An empty batch cannot change permissions, even if the rejection check regresses.
    const data = coder.encode([execution.inputs[0]], [[]]);
    const intent = await signedMeta(chainId, reader, signer, method.selector, execution.selector,
        account.target, 0n, 0n, schema.operationType, data);
    if (!broadcast) {
        await assertRevert(account.connect(broadcaster).getFunction(method.name).staticCall(intent), "SignerNotAuthorized(address)", true);
        console.log("Verified SignerNotAuthorized on the existing Hedera Testnet proxy without broadcasting.");
        return;
    }
    await proveRejection(account, broadcaster, intent, async () => (await reader.getSupportedRoles()).join(","),
        { function: method.name, signer: signer.address }, method.name,
        new URL("deployment-role-rejection-296.json", import.meta.url));
}

async function main() {
    assert.equal((await provider.getNetwork()).chainId, chainId);
    assert(deploymentPath, "Pass a deployment manifest after --deployment");
    const deployment = JSON.parse(readFileSync(deploymentPath, "utf8"));
    assert.equal(BigInt(deployment.chainId), chainId, "The deployment manifest targets a different chain");
    const accountAddress = getAddress(deployment.addresses.StagedAccountProxy);
    const expectedImplementation = getAddress(deployment.addresses.StagedAccount);
    const proxy = new Contract(accountAddress, [
        "function implementation() view returns (address)",
        "function setupStage() view returns (uint8)",
    ], provider);
    const publicAccount = new Contract(accountAddress, readAbi(abiPath), provider);
    const [implementation, stage, protocolVersion] = await Promise.all([
        proxy.implementation(), proxy.setupStage(), publicAccount.protocolVersion(),
    ]);
    assert.equal(implementation, expectedImplementation, "The account uses a different Bloxchain implementation");
    assert.equal(stage, 3n, "Bloxchain account initialization is incomplete");
    const swapCommands = ["observe-swap", "prepare-swap", "verify-swap", "prove-swap-rejection", "execute-swap"];
    const commands = ["verify-account", "prepare", "observe", "deposit", "prove-rejection", "prove-role-rejection", "verify-question-policy",
        "revoke", "verify", ...swapCommands];
    const command = process.argv.find((arg) => commands.includes(arg));
    assert(command, `Specify one of: ${commands.join(", ")}`);
    if (swapCommands.includes(command)) {
        assert(!local && !broadcastJournal, "The SaucerSwap proof uses the Hedera Testnet proof runner");
        assert.equal(deploymentPath.href, new URL("hedera-testnet-deployment.json", import.meta.url).href,
            "Use the existing Lookout Hedera deployment for the swap proof");
    }
    if (command === "verify-account") {
        console.log(JSON.stringify({ chainId: Number(chainId), account: accountAddress, implementation, protocolVersion, setupStage: Number(stage) }));
        return;
    }
    if (command === "prove-role-rejection") {
        await proveRoleRejection(publicAccount, deployment);
        return;
    }
    if (command === "observe-swap") {
        const head = await provider.getBlock("latest");
        console.log(JSON.stringify({ chainId: Number(chainId), venue: "SaucerSwap V1", observedBlock: head.number,
            observedAt: head.timestamp, inputTinybar: testnetSwapAmount.toString(), quotedSauceRaw: (await swapQuote(head)).toString() }));
        return;
    }

    // The local deployment check finishes by handing ownership to the recovery wallet.
    const ownerAddress = await publicAccount.owner();
    const owner = local ? await provider.getSigner(2) : (
        ["prepare", "prepare-swap", "revoke"].includes(command) ? new Wallet(process.env.HEDERA_PRIVATE_KEY, provider)
            : new VoidSigner(ownerAddress, provider)
    );
    const broadcaster = local ? await provider.getSigner(1) : new Wallet(process.env.TEST_BROADCASTER_PRIVATE_KEY, provider);
    const agent = new Wallet(process.env.LOOKOUT_TEST_AGENT_PRIVATE_KEY);
    if (broadcastJournal) {
        assert.equal(command, "deposit", "The broker supports a fixed deposit only");
        assert.equal(accountAddress, getAddress(process.env.LOOKOUT_EXPECTED_HEDERA_ACCOUNT));
        assert.equal(agent.address, getAddress(process.env.LOOKOUT_EXPECTED_HEDERA_SIGNER));
    }
    const account = publicAccount.connect(owner);
    assert.equal(await account.owner(), owner.address);
    assert((await account.getBroadcasters()).includes(broadcaster.address), "Wrong broadcaster");
    assert(![owner.address, broadcaster.address, await account.getRecovery(), ZeroAddress].includes(agent.address),
        "Agent signer must be separate from system roles");
    if (!local) assert.equal(await provider.getBalance(agent.address), 0n, "Use an unfunded delegated test signer");

    if (swapCommands.includes(command)) {
        await runSwapProof(command, account, owner, broadcaster, agent);
        return;
    }
    if (command === "verify-question-policy") {
        assert(local, "The paid-question policy rehearsal is for the disposable local chain.");
        const snapshot = await provider.send("evm_snapshot", []);
        await verifyQuestionPolicyLocally(account, owner, broadcaster, agent, false);
        assert(await provider.send("evm_revert", [snapshot]));
        await verifyQuestionPolicyLocally(account, owner, broadcaster, agent, true);
        return;
    }

    const artifact = compileContract("AgentDepositVault.sol");
    const saved = existsSync(vaultPath) ? JSON.parse(readFileSync(vaultPath, "utf8")) : null;
    if (broadcastJournal) assert(saved?.verified && BigInt(saved.chainId) === chainId, "Verify the vault before enabling approvals");
    if (broadcastJournal) assert.equal(getAddress(saved.vault), getAddress(process.env.LOOKOUT_EXPECTED_HEDERA_VAULT));
    if (saved) assert.deepEqual([saved.account, saved.signer], [account.target, agent.address]);
    let deploymentRecord = saved;
    if (!saved) {
        assert.equal(command, "prepare", "Prepare the test agent before submitting a deposit");
        const factory = new ContractFactory(artifact.abi, artifact.evm.bytecode.object, owner);
        const receipt = await send(owner, await factory.getDeployTransaction(account.target, owner.address, depositedAmount, depositedAmount * 2n));
        deploymentRecord = {
            chainId: Number(chainId), account: account.target, signer: agent.address,
            vault: receipt.contractAddress, deploymentTx: receipt.hash,
        };
        writeFileSync(vaultPath, JSON.stringify(deploymentRecord, null, 2) + "\n");
    }

    const vault = new Contract(getAddress(deploymentRecord.vault), artifact.abi, owner);
    assert.equal(await vault.account(), account.target);
    assert.equal(await vault.beneficiary(), owner.address);
    assert.equal(await vault.perDepositLimit(), depositedAmount);
    assert.equal(await vault.lifetimeLimit(), depositedAmount * 2n);
    const depositSelector = vault.interface.getFunction("deposit").selector;
    const handler = account.interface.getFunction("requestAndApproveExecution").selector;
    const createDeposit = (signer, value, target = vault.target) =>
        signedMeta(chainId, account, signer, handler, depositSelector, target, value, 100_000n, id(operationName), "0x");

    if (command === "prepare") {
        if (await provider.getBalance(broadcaster.address) < parseEther("1")) {
            await send(owner, { to: broadcaster.address, value: parseEther("2") });
        }
        const registered = (await account.getSupportedFunctions()).includes(depositSelector);
        if (!registered) {
            await configure(account, owner, broadcaster, "guardConfigBatchRequestAndApprove", "executeGuardConfigBatch", [
                batchAction(2, ["string", "string", "uint8[]"], ["deposit()", operationName, [txAction.sign, txAction.execute]]),
                batchAction(0, ["bytes4", "address"], [depositSelector, vault.target]),
            ]);
        }
        assert((await account.getFunctionWhitelistTargets(depositSelector)).includes(vault.target),
            "The recorded vault is missing from the on-chain allowlist");
        if (!(await account.getSupportedRoles()).includes(role)) {
            await configure(account, owner, broadcaster, "roleConfigBatchRequestAndApprove", "executeRoleConfigBatch", [
                batchAction(0, ["string", "uint256"], [roleName, 1]),
                batchAction(2, ["bytes32", "address"], [role, agent.address]),
                permission(role, handler, txAction.sign),
                permission(role, depositSelector, txAction.sign),
                permission(broadcasterRole, depositSelector, txAction.execute),
            ]);
        } else {
            assert(await account.hasRole(role, agent.address), "The test agent role has been revoked or belongs to a different signer");
        }
        if (await provider.getBalance(account.target) < parseEther("0.04")) {
            await send(owner, { to: account.target, value: parseEther("0.04") });
        }
        console.log(JSON.stringify(deploymentRecord));
        return;
    }

    if (command === "revoke") {
        assert(await account.hasRole(role, agent.address));
        await configure(account, owner, broadcaster, "roleConfigBatchRequestAndApprove", "executeRoleConfigBatch", [
            batchAction(3, ["bytes32", "address"], [role, agent.address]),
        ]);
        const revoked = await createDeposit(agent, depositedAmount);
        await assertRevert(account.connect(broadcaster).requestAndApproveExecution.staticCall(revoked), "SignerNotAuthorized(address)");
        console.log("Revoked signer rejected");
        return;
    }

    if (command === "observe") {
        const block = await provider.getBlock("latest");
        console.log(JSON.stringify({
            chainId: Number(chainId), block: block.number, timestamp: block.timestamp,
            walletBalanceWei: (await provider.getBalance(account.target)).toString(),
            nextDeposit: "0.01 HBAR", expiryTimestamp: Number(await vault.expiresAt()),
            completedDeposits: Number(await vault.totalDeposited() / depositedAmount),
            lifetimeDepositLimit: 2, signerAuthorized: await account.hasRole(role, agent.address),
        }));
        return;
    }

    if (command === "deposit") {
        const index = process.argv.indexOf("--decision");
        assert(index >= 0 && process.argv[index + 1], "Pass --decision with the agent's JSON decision file");
        const decision = JSON.parse(readFileSync(process.argv[index + 1], "utf8"));
        assert(["deposit", "hold"].includes(decision.action), "Unrecognized agent action");
        assert(typeof decision.reason === "string" && decision.reason.trim().length > 0 && decision.reason.length <= 1000,
            "The agent must include a concise decision reason");
        if (decision.action === "hold") {
            console.log("Agent chose to hold");
            return;
        }
        const block = await provider.getBlock(decision.observedBlock);
        const head = await provider.getBlock("latest");
        assert(Number.isSafeInteger(decision.observedBlock) && block && head.timestamp - block.timestamp <= 300 &&
            block.number <= head.number, "Agent decision must reference a recent block");
    }

    const relay = account.connect(broadcaster);
    assert(await account.hasRole(role, agent.address), "Agent is not authorized");
    if (command === "prove-rejection") {
        assert(saved?.verified, "Verify the vault and signer before broadcasting a rejection test");
        assert(local || process.argv.includes("--broadcast-rejection"),
            "A rejected Hedera transaction uses test HBAR for fees. Pass --broadcast-rejection after verification.");
        await proveRejection(account, broadcaster, await createDeposit(Wallet.createRandom(), depositedAmount),
            vault.totalDeposited, { vault: vault.target });
        return;
    }
    await assertRevert(relay.requestAndApproveExecution.staticCall(
        await createDeposit(Wallet.createRandom(), depositedAmount),
    ), "SignerNotAuthorized(address)");
    await assertRevert(relay.requestAndApproveExecution.staticCall(
        await createDeposit(agent, depositedAmount, broadcaster.address),
    ), "TargetNotWhitelisted(address,bytes4)");
    const outsiderDeposit = { to: vault.target, from: owner.address, value: parseEther("0.01"), data: depositSelector };
    await assertRevert(provider.call(outsiderDeposit), "Unauthorized()");
    const overLimit = { ...outsiderDeposit, from: account.target, value: parseEther("0.02") };
    await assertRevert(provider.call(overLimit), "OutsidePolicy()");
    await provider.call({ ...overLimit, value: parseEther("0.01") });
    const meta = await createDeposit(agent, depositedAmount);
    if (command === "verify") {
        await relay.requestAndApproveExecution.staticCall(meta);
        writeFileSync(vaultPath, JSON.stringify({ ...deploymentRecord, verified: true }, null, 2) + "\n");
        console.log("Verified live Bloxchain simulation and unauthorized, target, and cap denials");
        return;
    }
    const before = await vault.totalDeposited();
    assert(before + depositedAmount <= await vault.lifetimeLimit(), "The test policy budget is exhausted");
    const receipt = await submit(account, broadcaster, "requestAndApproveExecution", meta);
    assert.equal(await vault.totalDeposited(), before + depositedAmount);
    await assertRevert(relay.requestAndApproveExecution.staticCall(meta), "InvalidNonce(uint256,uint256)");
    const evidence = { ...deploymentRecord, verified: true, depositTx: receipt.hash, verifiedVaultIncrease: depositedAmount.toString() };
    if (!broadcastJournal) writeFileSync(vaultPath, JSON.stringify(evidence, null, 2) + "\n");
    console.log(JSON.stringify(evidence));
}

try {
    await main();
} catch (error) {
    const selector = typeof error.data === "string" && /^0x[0-9a-f]{8}/i.test(error.data) ? error.data.slice(0, 10) : "";
    console.error([error.shortMessage || error.message, selector].filter(Boolean).join(" "));
    process.exitCode = 1;
} finally {
    await provider.destroy();
}
