#!/usr/bin/env python3
"""OrbitReceipt verifier: turn a Stellar tx hash into a human receipt.

Fetches a transaction + its operations from Horizon (testnet or mainnet),
extracts payment legs, applies simple policy checks (cap, allowlist),
and emits a canonical JSON receipt whose SHA-256 can be anchored in the
Soroban receipt-anchor contract. No keys, no custody, read-only.
"""
import argparse, hashlib, json, sys, urllib.request, urllib.error

HORIZON = {
    "testnet": "https://horizon-testnet.stellar.org",
    "mainnet": "https://horizon.stellar.org",
}

def fetch(url):
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "orbit-receipt/0.1"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)

def payment_legs(ops):
    legs = []
    for op in ops:
        t = op.get("type")
        if t in ("payment", "path_payment_strict_receive", "path_payment_strict_send"):
            legs.append({
                "from": op.get("from") or op.get("source_account"),
                "to": op.get("to"),
                "amount": op.get("amount"),
                "asset": op.get("asset_code") or "XLM",
                "asset_issuer": op.get("asset_issuer"),
                "type": t,
            })
        elif t == "invoke_host_function":
            changes = [c for c in (op.get("asset_balance_changes") or []) if c.get("type") == "transfer"]
            if changes:
                for c in changes:
                    legs.append({
                        "from": c.get("from"),
                        "to": c.get("to"),
                        "amount": c.get("amount"),
                        "asset": c.get("asset_code") or "XLM",
                        "asset_issuer": c.get("asset_issuer"),
                        "type": "soroban_transfer",
                    })
            else:
                legs.append({
                    "from": op.get("source_account"),
                    "to": None,
                    "amount": None,
                    "asset": None,
                    "asset_issuer": None,
                    "type": t,
                    "note": "Soroban invocation with no token transfer",
                })
    return legs

def build_receipt(network, tx_hash, cap=None, allowlist=None):
    base = HORIZON[network]
    tx = fetch(f"{base}/transactions/{tx_hash}")
    ops = fetch(f"{base}/transactions/{tx_hash}/operations?limit=200")["_embedded"]["records"]
    legs = payment_legs(ops)
    checks = []
    verdict = "SETTLED" if tx.get("successful") else "FAILED"
    if cap is not None and tx.get("successful"):
        for leg in legs:
            if leg["amount"] is not None and float(leg["amount"]) > cap:
                checks.append(f"OVER_CAP {leg['amount']} > {cap}")
                verdict = "POLICY_BREACH"
    if allowlist and tx.get("successful"):
        for leg in legs:
            if leg["to"] and leg["to"] not in allowlist:
                checks.append(f"NOT_ALLOWLISTED {leg['to']}")
                verdict = "POLICY_BREACH"
    if not legs:
        checks.append("NO_PAYMENT_LEGS")
        if verdict == "SETTLED":
            verdict = "SETTLED_NO_PAYMENT"
    receipt = {
        "product": "OrbitReceipt",
        "version": 2,
        "policy": {"cap": str(cap) if cap is not None else None, "allowlist": sorted(allowlist) if allowlist else None},
        "network": network,
        "tx_hash": tx_hash,
        "ledger": tx.get("ledger"),
        "created_at": tx.get("created_at"),
        "successful": tx.get("successful"),
        "source_account": tx.get("source_account"),
        "fee_charged_stroops": tx.get("fee_charged"),
        "memo": tx.get("memo"),
        "operation_count": tx.get("operation_count"),
        "payment_legs": legs,
        "policy_checks": checks,
        "verdict": verdict,
    }
    canonical = json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()
    receipt["receipt_sha256"] = hashlib.sha256(canonical).hexdigest()
    return receipt

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("tx_hash")
    ap.add_argument("--network", choices=HORIZON, default="testnet")
    ap.add_argument("--cap", type=float, default=None, help="per-leg amount cap; breach flags POLICY_BREACH")
    ap.add_argument("--allow", action="append", default=None, help="allowlisted recipient (repeatable)")
    args = ap.parse_args()
    try:
        receipt = build_receipt(args.network, args.tx_hash, args.cap, args.allow)
    except urllib.error.HTTPError as e:
        print(json.dumps({"error": f"Horizon HTTP {e.code}", "tx_hash": args.tx_hash, "network": args.network}))
        return 2
    print(json.dumps(receipt, indent=2))
    return 0

if __name__ == "__main__":
    sys.exit(main())
