import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { x402Facilitator } from "@x402/core/facilitator";
import { ExactHederaScheme } from "@x402/hedera/exact/facilitator";
import {
  Client, PrivateKey, createHederaSignAndSubmitTransaction, createHederaVerifyPayerSignature,
  createHederaPreflightTransfer, createHederaResolveEvmAddress, createHederaGetTokenCustomFees,
  createHederaSimulateContractCall, createHederaSubmitContractExecute, createHederaGetTransactionRecord,
} from "@x402/hedera";

const network = "hedera:testnet";
const method = "transferExecutor";
const accountId = /^0\.0\.[1-9][0-9]{0,19}$/;
const feePayer = process.env.LOOKOUT_X402_FEE_PAYER;
const executors = (process.env.LOOKOUT_X402_EXECUTORS ?? "").split(",").filter(Boolean);
if (!accountId.test(feePayer ?? "") || executors.length > 12 ||
    executors.some(id => !accountId.test(id)) || new Set(executors).size !== executors.length) {
  throw new Error("Configure a Testnet fee payer and explicitly admitted executor IDs.");
}
const key = PrivateKey.fromStringECDSA(readFileSync(process.env.LOOKOUT_X402_KEY_FILE ?? "/run/lookout/x402-key", "utf8").trim());
const forTestnet = name => {
  if (name !== network) throw new Error("Only Hedera Testnet is supported.");
  return Client.forTestnet().setOperator(feePayer, key);
};
const signer = {
  getAddresses: () => [feePayer],
  signAndSubmitTransaction: createHederaSignAndSubmitTransaction(forTestnet, key),
  verifyPayerSignature: createHederaVerifyPayerSignature(),
  preflightTransfer: createHederaPreflightTransfer(),
  resolveEvmAddress: createHederaResolveEvmAddress(),
  getTokenCustomFees: createHederaGetTokenCustomFees(),
  simulateContractCall: createHederaSimulateContractCall(),
  submitContractExecute: createHederaSubmitContractExecute(forTestnet, key),
  getTransactionRecord: createHederaGetTransactionRecord(),
};
const facilitator = new x402Facilitator().register(network, new ExactHederaScheme(signer, executors.length ? {
  transferExecutor: { executors: { [network]: executors }, gasLimit: 1_600_000 },
} : {}));
const supported = facilitator.getSupported();
Object.assign(supported.kinds[0].extra, { assetTransferMethods: [method], executors });

function reply(res, status, value) {
  res.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" });
  res.end(JSON.stringify(value));
}
async function readJson(req) {
  const parts = [];
  let length = 0;
  for await (const part of req) {
    length += part.length;
    if (length > 65536) throw new Error("Request too large.");
    parts.push(part);
  }
  return JSON.parse(Buffer.concat(parts));
}
const server = createServer(async (req, res) => {
  if (req.method === "GET" && req.url === "/supported") return reply(res, 200, supported);
  if (req.method !== "POST" || !["/verify", "/settle"].includes(req.url)) return reply(res, 404, { error: "Unknown endpoint." });
  let parsed;
  try { parsed = await readJson(req); }
  catch { return reply(res, 400, { error: "Invalid request body." }); }
  const { x402Version, paymentPayload, paymentRequirements } = parsed ?? {};
  if (x402Version !== 2 || paymentPayload?.x402Version !== 2 || paymentRequirements?.network !== network ||
      paymentRequirements?.scheme !== "exact" || paymentRequirements?.asset !== "0.0.0" ||
      paymentRequirements?.extra?.assetTransferMethod !== method ||
      !Array.isArray(paymentRequirements?.extra?.executors) ||
      !paymentRequirements.extra.executors.includes(paymentPayload?.payload?.executor) ||
      !executors.includes(paymentPayload.payload.executor) ||
      paymentRequirements.extra.executors.some(id => !executors.includes(id))) {
    return reply(res, 400, { error: "Expected an admitted native-HBAR executor on Hedera Testnet." });
  }
  try {
    const response = req.url === "/verify"
      ? await facilitator.verify(paymentPayload, paymentRequirements)
      : await facilitator.settle(paymentPayload, paymentRequirements);
    reply(res, 200, response);
  } catch {
    reply(res, 502, { error: "The facilitator could not complete the request." });
  }
});
server.requestTimeout = 30_000;
server.listen(9402, process.env.LOOKOUT_X402_BIND ?? "127.0.0.1");
function stop() { server.close(); }
process.once("SIGINT", stop);
process.once("SIGTERM", stop);
