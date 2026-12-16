// OrbitReceipt web logic — pure functions mirror verifier/orbit_receipt.py
// exactly, so the web receipt_sha256 equals the CLI receipt_sha256 for the
// same tx + policy (canonical JSON: sorted keys, no spaces, same fields).
"use strict";
const HORIZON = { testnet: "https://horizon-testnet.stellar.org", mainnet: "https://horizon.stellar.org" };

function paymentLegs(ops) {
  const legs = [];
  for (const op of ops) {
    const t = op.type;
    if (["payment", "path_payment_strict_receive", "path_payment_strict_send"].includes(t)) {
      legs.push({ from: op.from || op.source_account || null, to: op.to || null,
        amount: op.amount ?? null, asset: op.asset_code || "XLM",
        asset_issuer: op.asset_issuer || null, type: t });
    } else if (t === "invoke_host_function") {
      const changes = (op.asset_balance_changes || []).filter(c => c.type === "transfer");
      if (changes.length) {
        for (const c of changes) legs.push({ from: c.from || null, to: c.to || null,
          amount: c.amount ?? null, asset: c.asset_code || "XLM",
          asset_issuer: c.asset_issuer || null, type: "soroban_transfer" });
      } else {
        legs.push({ from: op.source_account || null, to: null, amount: null, asset: null,
          asset_issuer: null, type: t, note: "Soroban invocation with no token transfer" });
      }
    }
  }
  return legs;
}

// Python json.dumps(sort_keys=True, separators=(",",":")) equivalent.
// Python renders floats like 5.0 as "5.0"; cap is stored as str(cap) in the
// receipt, and JS String(5) === "5" while Python str(5.0) === "5.0".
function pyFloatStr(x) {
  if (Number.isInteger(x)) return x.toFixed(1);
  return String(x).replace(/e([+-])(\d)$/, "e$10$2");
}
// Money is integer stroops (BigInt), never float. Horizon amounts are
// decimal strings with <=7 places; caps likewise.
function toStroops(v) {
  if (v === null || v === undefined) return null;
  const m = String(v).trim().match(/^(-?)(\d+)(?:\.(\d{1,7}))?$/);
  if (!m) return null;
  const n = BigInt(m[2]) * 10000000n + BigInt((m[3] || "").padEnd(7, "0"));
  return m[1] ? -n : n;
}
function stroopsStr(n) { // fixed 7dp, mirrors Python Decimal sum rendering
  const neg = n < 0n, a = neg ? -n : n;
  return (neg ? "-" : "") + (a / 10000000n) + "." + String(a % 10000000n).padStart(7, "0");
}
function capStr(n) { // legacy canonical cap string: 5 -> "5.0", 1 stroop -> "1e-07"
  if (n % 10000000n === 0n) return (n / 10000000n) + ".0";
  if (n > 0n && n < 1000n) {
    const digits = String(n).replace(/0+$/, "");
    return (digits.length > 1 ? digits[0] + "." + digits.slice(1) : digits) + "e-07";
  }
  return stroopsStr(n).replace(/0+$/, "").replace(/\.$/, ".0");
}
// Python json.dumps default ensure_ascii=True escapes non-ASCII as \uXXXX.
function pyJsonString(s) {
  return JSON.stringify(s).replace(/[\u0080-\uffff]/g,
    c => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));
}

const STABLECOINS = new Set(["USDC","EURC","PYUSD","USDP"]);
const ANCHOR_CONTRACT = "CCGDKDJXRD2LNRGT2SJ6R7DXZNEMLHOAXTW36QL7DO6IGMLDN32I53UC";
const SOROBAN_RPC = { testnet: "https://soroban-testnet.stellar.org", mainnet: "https://mainnet.sorobanrpc.com" };

function classifyLeg(leg, opSource, legsInTx) {
  let score = 0; const reasons = [];
  const amt = toStroops(leg.amount);
  if (leg.type === "soroban_transfer") {
    score += 2; reasons.push("SEP-41 Soroban transfer");
    if (legsInTx === 1) { score += 2; reasons.push("single transfer leg (x402 exact shape)"); }
    if (opSource && leg.from && opSource !== leg.from) { score += 3; reasons.push("facilitator-sponsored: tx source != payer"); }
  }
  if (STABLECOINS.has(leg.asset)) {
    score += 2; reasons.push(`stablecoin ${leg.asset}`);
    if (amt !== null && amt > 0n && amt <= 10000000n) { score += 2; reasons.push("micropayment <= 1 stablecoin"); }
  } else if (leg.asset === "XLM" && amt !== null && amt > 0n && amt <= 50000000n) {
    score += 1; reasons.push("small XLM payment");
  }
  return { label: score >= 9 ? "likely_x402" : score >= 4 ? "possible_agent" : "other", score, reasons };
}

function parseCaps(cap, capSpecs) {
  const caps = {};
  if (cap !== null && cap !== undefined && cap !== "") caps["*"] = toStroops(cap);
  for (const spec of capSpecs || []) {
    const i = spec.indexOf(":");
    if (i < 1) throw new Error(`bad cap ${spec}, want ASSET:AMOUNT`);
    caps[spec.slice(0, i).toUpperCase()] = toStroops(spec.slice(i + 1));
  }
  return Object.keys(caps).length ? caps : null;
}

// --- Anchor read-back: zero-dep XDR for DataKey::Anchor(hash) ---
function u32be(n) { const b = new Uint8Array(4); new DataView(b.buffer).setUint32(0, n); return b; }
function xdrBytes(b) { const pad = (4 - b.length % 4) % 4; const out = new Uint8Array(4 + b.length + pad);
  out.set(u32be(b.length)); out.set(b, 4); return out; }
function concatBytes(parts) { const out = new Uint8Array(parts.reduce((a, p) => a + p.length, 0));
  let o = 0; for (const p of parts) { out.set(p, o); o += p.length; } return out; }
function hexToBytes(h) { return Uint8Array.from(h.match(/../g).map(x => parseInt(x, 16))); }
function b64(bytes) { return btoa(String.fromCharCode(...bytes)); }
function strkeyPayload(s) {
  const A = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"; let bits = 0, val = 0; const out = [];
  for (const c of s.replace(/=+$/, "")) { val = (val << 5) | A.indexOf(c); bits += 5;
    if (bits >= 8) { out.push((val >>> (bits - 8)) & 255); bits -= 8; } }
  return Uint8Array.from(out.slice(1, -2));
}
function strkeyEncode(version, payload) {
  const data = concatBytes([Uint8Array.from([version]), payload]);
  let crc = 0;
  for (const byte of data) { crc ^= byte << 8;
    for (let i = 0; i < 8; i++) crc = (crc & 0x8000) ? ((crc << 1) ^ 0x1021) & 0xffff : (crc << 1) & 0xffff; }
  const full = concatBytes([data, Uint8Array.from([crc & 255, crc >> 8])]);
  const A = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"; let bits = 0, val = 0, out = "";
  for (const byte of full) { val = (val << 8) | byte; bits += 8;
    while (bits >= 5) { out += A[(val >>> (bits - 5)) & 31]; bits -= 5; } }
  if (bits > 0) out += A[(val << (5 - bits)) & 31];
  return out;
}
function anchorLedgerKey(contract, receiptHashHex) {
  const key = concatBytes([u32be(16), u32be(1), u32be(2), u32be(15),
    xdrBytes(new TextEncoder().encode("Anchor")), u32be(13), xdrBytes(hexToBytes(receiptHashHex))]);
  return b64(concatBytes([u32be(6), u32be(1), strkeyPayload(contract), key, u32be(1)]));
}
function parseAnchorValue(xdrB64) {
  const b = Uint8Array.from(atob(xdrB64), c => c.charCodeAt(0));
  const dv = new DataView(b.buffer, b.byteOffset, b.byteLength);
  let o = 44; // data type, ext, ScAddress type+contract
  const rd = () => { const v = dv.getUint32(o); o += 4; return v; };
  const rdBytes = () => { const n = rd(); const v = b.slice(o, o + n); o += n + ((4 - n % 4) % 4); return v; };
  rd(); rd(); rd(); rd(); rdBytes(); rd(); rdBytes(); rd(); // key vec + durability
  rd(); rd(); const n = rd(); // ScMap type, present, count
  const fields = {};
  for (let i = 0; i < n; i++) {
    rd(); const name = new TextDecoder().decode(rdBytes());
    const t = rd();
    if (t === 5) { fields[name] = Number(dv.getBigUint64(o)); o += 8; }
    else if (t === 3) fields[name] = rd();
    else if (t === 13) fields[name] = [...rdBytes()].map(x => x.toString(16).padStart(2, "0")).join("");
    else if (t === 18) { const kind = rd(); if (kind === 0) { o += 4; fields[name] = strkeyEncode(48, b.slice(o, o + 32)); o += 32; }
      else { fields[name] = [...b.slice(o, o + 32)].map(x => x.toString(16).padStart(2, "0")).join(""); o += 32; } }
    else throw new Error("unsupported ScVal type " + t);
  }
  const verdicts = ["SETTLED", "FAILED", "POLICY_BREACH", "SETTLED_NO_PAYMENT"];
  if ("verdict" in fields) fields.verdict_label = verdicts[fields.verdict] || "?";
  return fields;
}
async function readAnchor(network, receiptHashHex, contract = ANCHOR_CONTRACT) {
  const resp = await (await fetch(SOROBAN_RPC[network], { method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "getLedgerEntries",
      params: { keys: [anchorLedgerKey(contract, receiptHashHex)] } }) })).json();
  const entries = resp.result && resp.result.entries || [];
  if (!entries.length) return null;
  return { ...parseAnchorValue(entries[0].xdr),
           last_modified_ledger: entries[0].lastModifiedLedgerSeq, contract };
}

function buildReceipt(network, txHash, tx, ops, cap, allowlist, capSpecs) {
  const legs = paymentLegs(ops);
  for (const leg of legs) leg.classification = classifyLeg(leg, tx.source_account, legs.length);
  const caps = parseCaps(cap, capSpecs);
  const checks = [];
  let verdict = tx.successful ? "SETTLED" : "FAILED";
  if (caps && tx.successful) {
    for (const leg of legs) {
      if (leg.amount === null) continue;
      const limit = caps[leg.asset] !== undefined ? caps[leg.asset] : caps["*"];
      if (limit !== undefined && limit !== null && toStroops(leg.amount) > limit) {
        checks.push(`OVER_CAP ${leg.amount} ${leg.asset} > ${capStr(limit)} ${leg.asset}`);
        verdict = "POLICY_BREACH";
      }
    }
  }
  if (allowlist && allowlist.length && tx.successful) {
    for (const leg of legs) {
      if (leg.to && !allowlist.includes(leg.to)) {
        checks.push(`NOT_ALLOWLISTED ${leg.to}`);
        verdict = "POLICY_BREACH";
      }
    }
  }
  if (!legs.length) {
    checks.push("NO_PAYMENT_LEGS");
    if (verdict === "SETTLED") verdict = "SETTLED_NO_PAYMENT";
  }
  return {
    product: "OrbitReceipt", version: 3,
    policy: { caps: caps ? Object.fromEntries(Object.entries(caps).sort().map(([k, v]) => [k, capStr(v)])) : null,
              allowlist: allowlist && allowlist.length ? [...allowlist].sort() : null },
    network, tx_hash: txHash,
    ledger: tx.ledger ?? null, created_at: tx.created_at ?? null,
    successful: tx.successful ?? null, source_account: tx.source_account ?? null,
    fee_charged_stroops: tx.fee_charged ?? null, memo: tx.memo ?? null,
    operation_count: tx.operation_count ?? null,
    payment_legs: legs, policy_checks: checks, verdict,
  };
}

function canonical(value) {
  if (typeof value === "string") return pyJsonString(value);
  if (value === null || typeof value !== "object") return JSON.stringify(value);
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  return "{" + Object.keys(value).sort()
    .map(k => pyJsonString(k) + ":" + canonical(value[k])).join(",") + "}";
}

async function sha256Hex(s) {
  const b = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(b)].map(x => x.toString(16).padStart(2, "0")).join("");
}

// Observatory aggregation — mirrors verifier/observatory.py summarize().
function summarize(ops) {
  const legs = []; let settled = 0, failed = 0;
  for (const op of ops) {
    const ok = op.transaction_successful !== false;
    for (const leg of paymentLegs([op]).filter(l => l.amount !== null)) {
      legs.push({ ...leg, tx_hash: op.transaction_hash || null, successful: ok,
                  created_at: op.created_at || null,
                  classification: classifyLeg(leg, op.source_account, paymentLegs([op]).filter(l => l.amount !== null).length),
                  facilitator: op.source_account && op.source_account !== leg.from ? op.source_account : null });
      if (ok) settled++; else failed++;
    }
  }
  const volume = {}, recipients = {}, payers = {}, recipVol = {};
  for (const leg of legs) {
    if (!leg.successful) continue;
    const amt = toStroops(leg.amount) || 0n;
    volume[leg.asset] = (volume[leg.asset] || 0n) + amt;
    if (leg.to) { recipients[leg.to] = (recipients[leg.to] || 0) + 1;
      const k = leg.to + "|" + leg.asset; recipVol[k] = (recipVol[k] || 0n) + amt; }
    if (leg.from) payers[leg.from] = (payers[leg.from] || 0) + 1;
  }
  const top = (obj, n) => Object.entries(obj).sort((a, b) => b[1] - a[1]).slice(0, n);
  return {
    operations_scanned: ops.length, payment_legs: legs.length,
    settled_legs: settled, failed_legs: failed,
    failure_rate: legs.length ? Math.round(failed / legs.length * 10000) / 10000 : 0,
    volume_by_asset: Object.fromEntries(Object.entries(volume).map(([a, v]) => [a, stroopsStr(v)])),
    top_recipients: top(recipients, 10).map(([account, payments]) => ({
      account, payments,
      volume: Object.fromEntries(Object.entries(recipVol)
        .filter(([k]) => k.startsWith(account + "|"))
        .map(([k, v]) => [k.split("|")[1], stroopsStr(v)])) })),
    top_payers: top(payers, 10).map(([account, payments]) => ({ account, payments })),
    recent_settlements: legs.filter(l => l.successful).slice(0, 10),
    recent_failures: legs.filter(l => !l.successful).slice(0, 10),
    agent_signal: {
      likely_x402_legs: legs.filter(l => l.classification.label === "likely_x402").length,
      possible_agent_legs: legs.filter(l => l.classification.label === "possible_agent").length,
      other_legs: legs.filter(l => l.classification.label === "other").length,
      note: "Heuristic: SEP-41 single transfer + facilitator-sponsored source + stablecoin micropayment. Signal, not proof.",
      top_facilitators: top(legs.filter(l => l.facilitator && l.classification.label === "likely_x402")
        .reduce((m, l) => (m[l.facilitator] = (m[l.facilitator] || 0) + 1, m), {}), 10)
        .map(([account, settlements]) => ({ account, settlements })),
      likely_x402_recent: legs.filter(l => l.classification.label === "likely_x402").slice(0, 10),
    },
  };
}

if (typeof module !== "undefined") {
  module.exports = { HORIZON, paymentLegs, buildReceipt, canonical, summarize, pyFloatStr, toStroops, capStr, pyJsonString, classifyLeg, parseCaps, anchorLedgerKey, parseAnchorValue, readAnchor, ANCHOR_CONTRACT };
}

// --- x402 binding — mirrors verifier/x402_binding.py bind() exactly ---
const KNOWN_SAC = {
  "CBIELTK6YBZJU5UP2WWQEUCYKLPU6AUNZ2BQ4WWFEIE3USCIHMXQDAMA": ["USDC", "GBBD47IF6LWK7P7MDEVSCWR7DPUWV3NY3DTQEVFL4NAT4AQH3ZLLFLA5"],
  "CCW67TSZV3SSS2HXMBQ5JFGCKJNXKZM7UQUWUZPUTHXSTZLEO7SJMI75": ["USDC", "GA5ZSEJYB37JRC5AVCIA5MOP4RHTM335X2KGX3IHOJAPP5RE34K4KZVN"],
  "CDLZFC3SYJYDZT7K67VZ75HPJVIEUVNIXF47ZG2FB2RMQQVU2HHGCYSC": ["XLM", null],
};
function legAtomic(amountStr, decimals = 7) {
  const [i, f = ""] = String(amountStr).split(".");
  return BigInt(i) * 10n ** BigInt(decimals) + BigInt((f + "0".repeat(decimals)).slice(0, decimals) || "0");
}
function atomicHuman(atomicStr, decimals = 7) { // Python Decimal str: 100000/10^7 = 0.01
  const a = BigInt(atomicStr), d = 10n ** BigInt(decimals);
  const i = a / d; let f = String(a % d).padStart(decimals, "0").replace(/0+$/, "");
  return f ? `${i}.${f}` : `${i}`;
}
async function bindX402(receipt, requirements, resource = null) {
  const checks = []; const passed = []; let assetUnverified = false;
  if (requirements.scheme !== "exact") checks.push(`UNSUPPORTED_SCHEME ${requirements.scheme}`); else passed.push("SCHEME_EXACT");
  const wantNet = { testnet: "stellar:testnet", mainnet: "stellar:pubnet" }[receipt.network];
  if (requirements.network !== wantNet) checks.push(`NETWORK_MISMATCH ${requirements.network} != ${wantNet}`); else passed.push("NETWORK_MATCH");
  if (!["SETTLED", "POLICY_BREACH"].includes(receipt.verdict)) checks.push(`NOT_SETTLED verdict=${receipt.verdict}`); else passed.push("SETTLED_ON_LEDGER");
  let wantAtomic = null;
  try { wantAtomic = BigInt(requirements.amount); } catch { checks.push("BAD_AMOUNT in requirements"); }
  const payTo = requirements.payTo, asset = requirements.asset || "";
  let matched = null;
  for (const leg of receipt.payment_legs || []) {
    if (leg.amount === null || leg.to !== payTo) continue;
    if (wantAtomic !== null && legAtomic(leg.amount) !== wantAtomic) continue;
    matched = leg; break;
  }
  if (!matched) {
    checks.push(`NO_LEG_MATCHES payTo=${payTo} amount=${wantAtomic !== null ? atomicHuman(requirements.amount) : "None"}`);
  } else if (true) { passed.push("PAYTO_MATCH", "AMOUNT_EXACT_ATOMIC"); if (asset.startsWith("C") && asset.length === 56) {
    const known = KNOWN_SAC[asset];
    if (!known) { assetUnverified = true;
      checks.push("ASSET_CONTRACT_UNVERIFIED Horizon leg has no SAC id; supply asset_contract_map"); }
    else {
      if (known[0] !== matched.asset) checks.push(`ASSET_MISMATCH ${known[0]} != ${matched.asset}`);
      else if (known[1] && matched.asset_issuer && matched.asset_issuer !== known[1])
        checks.push(`ASSET_ISSUER_MISMATCH ${known[1]} != ${matched.asset_issuer}`);
      else passed.push("ASSET_SAC_KNOWN_ISSUER_MATCH");
    }
  } else if (asset && asset !== matched.asset) {
    checks.push(`ASSET_MISMATCH ${asset} != ${matched.asset}`);
  } else if (asset) passed.push("ASSET_MATCH");
  }
  const hard = checks.filter(c => !c.startsWith("ASSET_CONTRACT_UNVERIFIED"));
  const verdict = hard.length ? "MISMATCH" : assetUnverified ? "BOUND_ASSET_UNVERIFIED" : "BOUND";
  const binding = {
    product: "OrbitReceipt x402 binding", version: 1,
    receipt_sha256: receipt.receipt_sha256 || null, tx_hash: receipt.tx_hash,
    challenge_sha256: await sha256Hex(canonical(resource ? { resource, requirements } : requirements)),
    resource, requirements, matched_leg: matched, checks, checks_passed: passed, verdict,
  };
  binding.binding_sha256 = await sha256Hex(canonical(binding));
  return binding;
}
if (typeof module !== "undefined") module.exports.bindX402 = bindX402;
