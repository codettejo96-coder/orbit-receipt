// Pay a third-party x402 endpoint on Stellar testnet and capture the
// challenge + settlement so OrbitReceipt can bind them (BOUND) afterwards.
//
// Default target is SDF's public demo endpoint: merchant AND facilitator are
// third parties, fees sponsored, 0.01 testnet USDC. The payer only signs a
// Soroban auth entry; the facilitator assembles + submits the transaction,
// so on-chain tx source != payer (the likely_x402 shape).
//
// Usage:
//   npm install
//   STELLAR_SECRET=S... node pay.mjs [url] [out.json]
// Writes out.json (default ../../docs/facilitator-proof-raw.json) with
// challenge, status, settle response, body excerpt. Never prints the secret.
import { writeFileSync } from "node:fs";
import { wrapFetchWithPaymentFromConfig, decodePaymentResponseHeader } from "@x402/fetch";
import { createEd25519Signer } from "@x402/stellar";
import { ExactStellarScheme } from "@x402/stellar/exact/client";

const url = process.argv[2] || "https://stellar.org/x402-demo/api/protected/testnet";
if (!process.env.STELLAR_SECRET) throw new Error("STELLAR_SECRET env required (testnet key, never commit it)");

// 1. Read the challenge before paying anything.
const unpaid = await fetch(url);
const pr = unpaid.headers.get("payment-required");
if (unpaid.status !== 402 || !pr) throw new Error(`expected 402 + payment-required, got ${unpaid.status}`);
const challenge = JSON.parse(Buffer.from(pr, "base64").toString("utf8"));
console.log("challenge:", JSON.stringify(challenge.accepts[0]));

// 2. Pay it. The facilitator (chosen by the merchant) settles on-chain.
const signer = createEd25519Signer(process.env.STELLAR_SECRET, "stellar:testnet");
const fetchWithPayment = wrapFetchWithPaymentFromConfig(fetch, {
  schemes: [{ network: "stellar:testnet", client: new ExactStellarScheme(signer) }],
});
const res = await fetchWithPayment(url);
const body = await res.text();
const settleHeader = res.headers.get("payment-response");
const settle = settleHeader ? decodePaymentResponseHeader(settleHeader) : null;
console.log("status:", res.status);
console.log("settle:", JSON.stringify(settle));
console.log("body excerpt:", body.slice(0, 200));
if (res.status !== 200 || !settle?.transaction) throw new Error("payment did not settle");

const out = process.argv[3] || new URL("../../docs/facilitator-proof-raw.json", import.meta.url);
writeFileSync(out,
  JSON.stringify({ url, challenge, http_status: res.status, settle, body_excerpt: body.slice(0, 500) }, null, 2));
console.log("wrote", String(out));
