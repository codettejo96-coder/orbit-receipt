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
function pyFloatStr(x) { return Number.isInteger(x) ? x.toFixed(1) : String(x); }

function buildReceipt(network, txHash, tx, ops, cap, allowlist) {
  const legs = paymentLegs(ops);
  const checks = [];
  let verdict = tx.successful ? "SETTLED" : "FAILED";
  if (cap !== null && cap !== undefined && !Number.isNaN(cap) && tx.successful) {
    for (const leg of legs) {
      if (leg.amount !== null && parseFloat(leg.amount) > cap) {
        checks.push(`OVER_CAP ${leg.amount} > ${pyFloatStr(cap)}`);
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
    product: "OrbitReceipt", version: 2,
    policy: { cap: (cap === null || cap === undefined || Number.isNaN(cap)) ? null : pyFloatStr(cap),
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
  if (value === null || typeof value !== "object") return JSON.stringify(value);
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  return "{" + Object.keys(value).sort()
    .map(k => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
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
                  created_at: op.created_at || null });
      if (ok) settled++; else failed++;
    }
  }
  const volume = {}, recipients = {}, payers = {}, recipVol = {};
  for (const leg of legs) {
    if (!leg.successful) continue;
    const amt = parseFloat(leg.amount);
    volume[leg.asset] = (volume[leg.asset] || 0) + amt;
    if (leg.to) { recipients[leg.to] = (recipients[leg.to] || 0) + 1;
      const k = leg.to + "|" + leg.asset; recipVol[k] = (recipVol[k] || 0) + amt; }
    if (leg.from) payers[leg.from] = (payers[leg.from] || 0) + 1;
  }
  const top = (obj, n) => Object.entries(obj).sort((a, b) => b[1] - a[1]).slice(0, n);
  return {
    operations_scanned: ops.length, payment_legs: legs.length,
    settled_legs: settled, failed_legs: failed,
    failure_rate: legs.length ? Math.round(failed / legs.length * 10000) / 10000 : 0,
    volume_by_asset: volume,
    top_recipients: top(recipients, 10).map(([account, payments]) => ({
      account, payments,
      volume: Object.fromEntries(Object.entries(recipVol)
        .filter(([k]) => k.startsWith(account + "|"))
        .map(([k, v]) => [k.split("|")[1], Math.round(v * 1e7) / 1e7])) })),
    top_payers: top(payers, 10).map(([account, payments]) => ({ account, payments })),
    recent_settlements: legs.filter(l => l.successful).slice(0, 10),
    recent_failures: legs.filter(l => !l.successful).slice(0, 10),
  };
}

if (typeof module !== "undefined") {
  module.exports = { HORIZON, paymentLegs, buildReceipt, canonical, summarize, pyFloatStr };
}
