// Web/CLI receipt-hash parity: same fixture through web/app.js must produce
// the canonical JSON Python's json.dumps(sort_keys, separators) produces.
const assert = require("assert");
const crypto = require("crypto");
const { buildReceipt, canonical, summarize } = require("../web/app.js");

const tx = { ledger: 6283457, created_at: "2026-12-16T10:00:00Z", successful: true,
  source_account: "GSRC", fee_charged: "100", memo: null, operation_count: 1 };
const ops = [{ type: "invoke_host_function", source_account: "GSRC",
  asset_balance_changes: [{ type: "transfer", from: "CAAA", to: "GBBB",
    amount: "10.0000000", asset_type: "native" }] }];
const receipt = buildReceipt("testnet", "abc123", tx, ops, 5, null);
assert.strictEqual(receipt.verdict, "POLICY_BREACH");
assert.deepStrictEqual(receipt.policy_checks, ["OVER_CAP 10.0000000 > 5.0"]);
const canon = canonical(receipt);
const expected = '{"created_at":"2026-12-16T10:00:00Z","fee_charged_stroops":"100","ledger":6283457,"memo":null,"network":"testnet","operation_count":1,"payment_legs":[{"amount":"10.0000000","asset":"XLM","asset_issuer":null,"from":"CAAA","to":"GBBB","type":"soroban_transfer"}],"policy":{"allowlist":null,"cap":"5.0"},"policy_checks":["OVER_CAP 10.0000000 > 5.0"],"product":"OrbitReceipt","source_account":"GSRC","successful":true,"tx_hash":"abc123","verdict":"POLICY_BREACH","version":2}';
assert.strictEqual(canon, expected);
const hash = crypto.createHash("sha256").update(canon).digest("hex");
console.log("canonical sha256", hash);

const s = summarize([{ type: "payment", from: "GA", to: "GM", amount: "1.0000000",
  transaction_hash: "x", transaction_successful: true }]);
assert.strictEqual(s.top_recipients[0].account, "GM");
console.log("web parity 2/2 PASS");
