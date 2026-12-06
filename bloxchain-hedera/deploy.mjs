import assert from "node:assert/strict";
import { existsSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { Contract, ContractFactory, JsonRpcProvider, Wallet, formatEther, getAddress } from "ethers";
import solc from "solc";

const local = process.argv.includes("--local");
const network = local ? "local" : "hedera-testnet";
const expectedChain = local ? 31337n : 296n;
const maxGas = 15_000_000n;
const outputFile = new URL(`deployment-${network}.json`, import.meta.url);
const rpcUrl = local ? "http://127.0.0.1:8545" : (process.env.HEDERA_RPC_URL || "https://testnet.hashio.io/api");
const provider = new JsonRpcProvider(rpcUrl, undefined, { cacheTimeout: -1 });

function readSource(path) {
    return readFileSync(new URL(path, import.meta.url), "utf8");
}

function compile() {
    const files = ["contracts/StagedAccount.sol", "contracts/StagedAccountProxy.sol"];
    const input = {
        language: "Solidity",
        sources: Object.fromEntries(files.map((file) => [file, { content: readSource(file) }])),
        settings: {
            evmVersion: "cancun",
            viaIR: true,
            optimizer: { enabled: true, runs: 200 },
            outputSelection: { "*": { "*": ["abi", "evm.bytecode", "evm.deployedBytecode.object"] } },
        },
    };
    const result = JSON.parse(solc.compile(JSON.stringify(input), {
        import: (path) => ({ contents: readSource(`node_modules/${path}`) }),
    }));
    const errors = result.errors?.filter(({ severity }) => severity === "error") ?? [];
    assert.equal(errors.length, 0, errors.map((error) => error.formattedMessage).join("\n"));
    return Object.values(result.contracts).flatMap(Object.entries);
}

function linkedBytecode(artifact, addresses) {
    const { object, linkReferences } = artifact.evm.bytecode;
    let code = object;
    for (const libraries of Object.values(linkReferences)) {
        for (const [name, offsets] of Object.entries(libraries)) {
            const address = addresses[name];
            assert(address, `Missing linked library ${name}`);
            for (const { start, length } of offsets) {
                code = code.slice(0, start * 2) + address.slice(2).toLowerCase() + code.slice((start + length) * 2);
            }
        }
    }
    return `0x${code}`;
}

async function transactionFees(transaction) {
    const estimate = await provider.estimateGas(transaction);
    const limit = estimate * 125n / 100n;
    assert(limit <= maxGas, `Estimate ${estimate} plus headroom exceeds the ${maxGas} gas budget`);
    if (local) return { gasLimit: limit };

    const gasPrice = BigInt(await provider.send("eth_gasPrice", []));
    const requiredBalance = limit * gasPrice;
    const balance = await provider.getBalance(transaction.from);
    assert(
        balance >= requiredBalance,
        `Next transaction requires ${formatEther(requiredBalance)} test HBAR at the relay gas price, but the signer has ${formatEther(balance)}`,
    );
    return { type: 0, gasPrice, gasLimit: limit };
}

async function main() {
    if (!local) {
        for (const name of ["HEDERA_PRIVATE_KEY", "BLOX_BROADCASTER", "BLOX_RECOVERY"]) {
            assert(process.env[name], `Set ${name} in .env before deploying`);
        }
    }
    assert.equal((await provider.getNetwork()).chainId, expectedChain, "Unexpected chain");
    const signer = local ? await provider.getSigner(0) : new Wallet(process.env.HEDERA_PRIVATE_KEY, provider);
    const owner = getAddress(await signer.getAddress());
    const broadcaster = getAddress(local ? await (await provider.getSigner(1)).getAddress() : process.env.BLOX_BROADCASTER);
    const recovery = getAddress(local ? await (await provider.getSigner(2)).getAddress() : process.env.BLOX_RECOVERY);
    assert.equal(new Set([owner, broadcaster, recovery]).size, 3, "Use separate owner, broadcaster, and recovery accounts");
    assert(await provider.getBalance(owner) > 0n, "Fund the deployment signer with test HBAR");
    const contracts = new Map(compile());
    const configuration = { owner, broadcaster, recovery, chainId: Number(expectedChain) };
    const deployment = !local && existsSync(outputFile)
        ? JSON.parse(readFileSync(outputFile, "utf8"))
        : { ...configuration, addresses: {}, receipts: {} };
    for (const [key, value] of Object.entries(configuration)) {
        assert.equal(deployment[key], value, `Existing deployment has a different ${key}`);
    }
    const temporaryOutput = new URL(`deployment-${network}.tmp.json`, import.meta.url);

    function record(label, receipt) {
        assert.equal(receipt.status, 1, `${label} failed`);
        deployment.receipts[label] = { tx: receipt.hash, gasUsed: Number(receipt.gasUsed) };
        writeFileSync(temporaryOutput, JSON.stringify(deployment, null, 2) + "\n");
        renameSync(temporaryOutput, outputFile);
        console.log(`${label}: ${receipt.gasUsed} gas (${receipt.hash})`);
    }

    async function deploy(name, ...args) {
        const artifact = contracts.get(name);
        assert(artifact.evm.deployedBytecode.object.length / 2 <= 24_576, `${name} exceeds the EVM code size limit`);
        const abi = name.endsWith("Definitions") || name === "EngineBlox" ? [] : artifact.abi;
        const recorded = deployment.addresses[name];
        if (recorded) {
            assert.notEqual(await provider.getCode(recorded), "0x", `No code at recorded ${name} address`);
            console.log(`Reusing ${name} at ${recorded}`);
            return new Contract(recorded, abi, signer);
        }
        const factory = new ContractFactory(abi, linkedBytecode(artifact, deployment.addresses), signer);
        const transaction = await factory.getDeployTransaction(...args);
        const contract = await factory.deploy(...args, await transactionFees({ ...transaction, from: owner }));
        const receipt = await contract.deploymentTransaction().wait();
        deployment.addresses[name] = await contract.getAddress();
        record(name, receipt);
        return contract;
    }

    for (const name of ["EngineBlox", "GuardControllerDefinitions", "RuntimeRBACDefinitions", "SecureOwnableDefinitions"]) {
        await deploy(name);
    }
    const implementation = await deploy("StagedAccount");
    const proxy = await deploy("StagedAccountProxy", await implementation.getAddress(), broadcaster, recovery);
    const account = new Contract(await proxy.getAddress(), contracts.get("StagedAccount").abi, signer);

    if (local) {
        await assert.rejects(proxy.connect(await provider.getSigner(1)).initializeNext.staticCall());
        await assert.rejects(implementation.initializeStage.staticCall(1, owner, broadcaster, recovery));
    }

    assert.equal(await proxy.implementation(), await implementation.getAddress(), "Unexpected proxy implementation");
    const completedStage = Number(await proxy.setupStage());
    assert(completedStage >= 0 && completedStage <= 3, "Unexpected setup stage");
    for (let stage = completedStage + 1; stage <= 3; stage++) {
        await assert.rejects(account.owner());
        const transaction = await proxy.initializeNext.populateTransaction();
        const fees = await transactionFees({ ...transaction, from: owner });
        record(`initializeStage${stage}`, await (await proxy.initializeNext(fees)).wait());
        assert.equal(await proxy.setupStage(), BigInt(stage));
    }

    assert.equal(await account.owner(), owner);
    assert.deepEqual(Array.from(await account.getBroadcasters()), [broadcaster]);
    assert.equal(await account.getRecovery(), recovery);
    assert.equal(await account.getTimeLockPeriodSec(), 86_400n);
    await assert.rejects(proxy.initializeNext.staticCall());
    await assert.rejects(account.initializeStage.staticCall(4, owner, broadcaster, recovery));

    if (local) {
        await assert.rejects(account.connect(await provider.getSigner(3)).transferOwnershipRequest.staticCall());
        const recoveryAccount = account.connect(await provider.getSigner(2));
        const txId = await recoveryAccount.transferOwnershipRequest.staticCall();
        record("ownershipRequest", await (await recoveryAccount.transferOwnershipRequest()).wait());
        await assert.rejects(recoveryAccount.transferOwnershipDelayedApproval.staticCall(txId));
        await provider.send("evm_increaseTime", [86_401]);
        await provider.send("evm_mine", []);
        record("ownershipApproval", await (await recoveryAccount.transferOwnershipDelayedApproval(txId)).wait());
        assert.equal(await account.owner(), recovery);
    }

    console.log(`Verified account at ${await proxy.getAddress()}`);
}

try {
    await main();
} catch (error) {
    console.error(error.info?.error?.message ?? error.shortMessage ?? error.message);
    process.exitCode = 1;
} finally {
    await provider.destroy();
}
