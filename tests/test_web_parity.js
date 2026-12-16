// Web/CLI receipt-hash parity: same fixture through web/app.js must produce
// the canonical JSON Python's json.dumps(sort_keys, separators) produces.
const assert = require("assert");
const crypto = require("crypto");
const { buildReceipt, canonical, summarize, classifyLeg, parseCaps, anchorLedgerKey, pyFloatStr, bindX402 } = require("../web/app.js");

const tx = { ledger: 6283457, created_at: "2026-12-16T10:00:00Z", successful: true,
  source_account: "GSRC", fee_charged: "100", memo: null, operation_count: 1 };
const ops = [{ type: "invoke_host_function", source_account: "GSRC",
  asset_balance_changes: [{ type: "transfer", from: "CAAA", to: "GBBB",
    amount: "10.0000000", asset_type: "native" }] }];
const receipt = buildReceipt("testnet", "abc123", tx, ops, 5, null);
assert.strictEqual(receipt.verdict, "POLICY_BREACH");
assert.deepStrictEqual(receipt.policy_checks, ["OVER_CAP 10.0000000 XLM > 5.0 XLM"]);
const canon = canonical(receipt);
const expected = '{"created_at":"2026-12-16T10:00:00Z","fee_charged_stroops":"100","ledger":6283457,"memo":null,"network":"testnet","operation_count":1,"payment_legs":[{"amount":"10.0000000","asset":"XLM","asset_issuer":null,"classification":{"label":"possible_agent","reasons":["SEP-41 Soroban transfer","single transfer leg (x402 exact shape)","facilitator-sponsored: tx source != payer"],"score":7},"from":"CAAA","to":"GBBB","type":"soroban_transfer"}],"policy":{"allowlist":null,"caps":{"*":"5.0"}},"policy_checks":["OVER_CAP 10.0000000 XLM > 5.0 XLM"],"product":"OrbitReceipt","source_account":"GSRC","successful":true,"tx_hash":"abc123","verdict":"POLICY_BREACH","version":3}';
assert.strictEqual(canon, expected);
const hash = crypto.createHash("sha256").update(canon).digest("hex");
console.log("canonical sha256", hash);

const s = summarize([{ type: "payment", from: "GA", to: "GM", amount: "1.0000000",
  transaction_hash: "x", transaction_successful: true }]);
assert.strictEqual(s.top_recipients[0].account, "GM");
assert.strictEqual(classifyLeg({type:"soroban_transfer",from:"GA",to:"GM",amount:"0.01",asset:"USDC"},"GF",1).label,"likely_x402");
assert.deepStrictEqual(parseCaps(null,["USDC:1","XLM:5"]),{USDC:10000000n,XLM:50000000n}); // integer stroops, no float money
assert.strictEqual(anchorLedgerKey("CCGDKDJXRD2LNRGT2SJ6R7DXZNEMLHOAXTW36QL7DO6IGMLDN32I53UC","6aa58ac4e81b3d9a0f51ad63941d97362d4978ddb75285551e69cd8894c1a867"),
 "AAAABgAAAAGMNQ03iPS2xNPUk+j8d8tIxZ3AvO2/QX8bvIMxY270jgAAABAAAAABAAAAAgAAAA8AAAAGQW5jaG9yAAAAAAANAAAAIGqlisToGz2aD1GtY5QdlzYtSXjdt1KFVR5pzYiUwahnAAAAAQ==");
assert.strictEqual(pyFloatStr(1e-7), "1e-07");
assert.strictEqual(canonical({memo: "caf\u00e9 \u2615"}), '{"memo":"caf\\u00e9 \\u2615"}');
// Binding parity: web bindX402 on the real facilitator proof must reproduce
// the Python binding_sha256 byte-for-byte (BOUND, third-party settlement).
const proof = require("../docs/facilitator-proof.json");
bindX402(proof.receipt, proof.challenge.accepts[0], proof.challenge.resource).then(b => {
  assert.strictEqual(b.verdict, "BOUND");
  assert.strictEqual(b.binding_sha256, proof.binding.binding_sha256);
  console.log("web parity 8/8 PASS (incl. facilitator BOUND binding)");
}).catch(e => { console.error(e); process.exit(1); });
