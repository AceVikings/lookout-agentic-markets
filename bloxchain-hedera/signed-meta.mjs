import { buildMetaTxTypedData, META_TX_TYPES } from "@bloxchain/sdk";

export async function signedMeta(chainId, account, signer, handler, selector, target, value, gas, operation, data, lifetime = 300) {
    const signRequestAndApprove = 3;
    const params = await account.createMetaTxParams(account.target, handler, signRequestAndApprove, lifetime, 0, signer.address);
    const unsigned = await account.generateUnsignedMetaTransactionForNew(
        signer.address, target, value, gas, operation, selector, data, params.toObject(),
    );
    const meta = unsigned.toObject(true);
    const { domain, message } = buildMetaTxTypedData(meta, account.target, chainId, await account.protocolVersion());
    const signature = await signer.signTypedData(domain, META_TX_TYPES, message);
    return { ...meta, signature };
}

