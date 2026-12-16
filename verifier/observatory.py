#!/usr/bin/env python3
"""OrbitReceipt observatory: who is actually getting paid on Stellar right now?

Scans the most recent Horizon operations, extracts every payment leg
(classic payments + Soroban token transfers), and aggregates them into
the view x402 operators are missing: top recipients (facilitators /
merchants), top payers (agents), settled vs failed counts, and volume
per asset. Read-only, zero dependencies.
"""
import argparse, json, sys
from collections import Counter, defaultdict
from decimal import Decimal
from orbit_receipt import HORIZON, fetch, payment_legs, classify_leg


def summarize(ops):
    """Pure aggregation over Horizon operation records (testable offline)."""
    legs, settled, failed = [], 0, 0
    for op in ops:
        ok = op.get("transaction_successful", True)
        op_legs = [l for l in payment_legs([op]) if l["amount"] is not None]
        for leg in op_legs:
            leg = dict(leg, tx_hash=op.get("transaction_hash"),
                       successful=bool(ok), created_at=op.get("created_at"),
                       classification=classify_leg(leg, op.get("source_account"), len(op_legs)),
                       facilitator=op.get("source_account") if op.get("source_account") != leg.get("from") else None)
            legs.append(leg)
            if ok:
                settled += 1
            else:
                failed += 1
    volume = defaultdict(Decimal)
    recipients, payers = Counter(), Counter()
    recipient_volume = defaultdict(Decimal)
    for leg in legs:
        if not leg["successful"]:
            continue
        amt = Decimal(str(leg["amount"]))
        volume[leg["asset"]] += amt
        if leg["to"]:
            recipients[leg["to"]] += 1
            recipient_volume[(leg["to"], leg["asset"])] += amt
        if leg["from"]:
            payers[leg["from"]] += 1
    labels = Counter(l["classification"]["label"] for l in legs)
    facilitators = Counter(l["facilitator"] for l in legs
                           if l["facilitator"] and l["classification"]["label"] == "likely_x402")
    top_recipients = [
        {"account": acct, "payments": n,
         "volume": {a: str(v) for (acc, a), v in recipient_volume.items() if acc == acct}}
        for acct, n in recipients.most_common(10)
    ]
    return {
        "product": "OrbitReceipt Observatory",
        "operations_scanned": len(ops),
        "payment_legs": len(legs),
        "settled_legs": settled,
        "failed_legs": failed,
        "failure_rate": round(failed / len(legs), 4) if legs else 0.0,
        "volume_by_asset": {a: str(v) for a, v in sorted(volume.items())},  # exact Decimal strings, no float money
        "top_recipients": top_recipients,
        "top_payers": [{"account": a, "payments": n} for a, n in payers.most_common(10)],
        "recent_settlements": [l for l in legs if l["successful"]][:10],
        "recent_failures": [l for l in legs if not l["successful"]][:10],
        "agent_signal": {
            "likely_x402_legs": labels.get("likely_x402", 0),
            "possible_agent_legs": labels.get("possible_agent", 0),
            "other_legs": labels.get("other", 0),
            "note": "Heuristic: SEP-41 single transfer + facilitator-sponsored source + stablecoin micropayment. Signal, not proof.",
            "top_facilitators": [{"account": a, "settlements": n} for a, n in facilitators.most_common(10)],
            "likely_x402_recent": [l for l in legs if l["classification"]["label"] == "likely_x402"][:10],
        },
    }


def scan(network="testnet", limit=200):
    """Live observatory scan; returns the summarize() report + network."""
    ops, url = [], f"{HORIZON[network]}/operations?order=desc&limit=200&include_failed=true"
    while len(ops) < limit and url:
        page = fetch(url)
        ops += page["_embedded"]["records"]
        url = page.get("_links", {}).get("next", {}).get("href")
    report = summarize(ops[:limit])
    report["network"] = network
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--network", choices=HORIZON, default="testnet")
    ap.add_argument("--limit", type=int, default=200, help="recent operations to scan (max 200/page)")
    args = ap.parse_args()
    report = scan(args.network, args.limit)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
