#!/usr/bin/env python3
"""OrbitReceipt market scan: is anyone actually transacting like an agent
on Stellar mainnet, and who are they?

Pages recent mainnet Horizon operations, extracts payment legs, classifies
agent/x402 signal (heuristic, reasons attached, never proof), and reports
the market facts a judge can re-run: window length, legs/day run-rate,
settled vs failed by label, stablecoin micropayment volume, and the repeat
actors (payers / merchants / facilitators seen >= 2 times) who are the
real users of these rails. None of these transactions is created by this
project. Read-only, zero dependencies.

Usage: python3 scripts/market_scan.py [--limit 20000] [--out docs/market.json]
"""
import argparse, json, os, sys, time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "verifier"))
from orbit_receipt import HORIZON, STABLECOINS, fetch, payment_legs, classify_leg  # noqa: E402


def scan_ops(network, limit):
    ops, url = [], f"{HORIZON[network]}/operations?order=desc&limit=200&include_failed=true"
    while len(ops) < limit and url:
        for attempt in range(3):
            try:
                page = fetch(url)
                break
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(2 * (attempt + 1))
        ops += page["_embedded"]["records"]
        url = page.get("_links", {}).get("next", {}).get("href")
    return ops[:limit]


def pct(sorted_vals, q):
    if not sorted_vals:
        return None
    i = min(len(sorted_vals) - 1, int(q * len(sorted_vals)))
    return str(sorted_vals[i])


def analyze(ops):
    legs = []
    for op in ops:
        ok = bool(op.get("transaction_successful", True))
        op_legs = [l for l in payment_legs([op]) if l["amount"] is not None]
        for leg in op_legs:
            cls = classify_leg(leg, op.get("source_account"), len(op_legs))
            legs.append(dict(
                leg, tx_hash=op.get("transaction_hash"), successful=ok,
                created_at=op.get("created_at"), label=cls["label"],
                facilitator=op.get("source_account")
                if op.get("source_account") != leg.get("from") else None))
    times = sorted(l["created_at"] for l in legs if l["created_at"])
    window_s = None
    if len(times) >= 2:
        fmt = "%Y-%m-%dT%H:%M:%SZ"
        window_s = (datetime.strptime(times[-1], fmt)
                    - datetime.strptime(times[0], fmt)).total_seconds() or None
    per_day = (lambda n: round(n * 86400 / window_s, 1)) if window_s else (lambda n: None)

    by_label = {}
    for label in ("likely_x402", "possible_agent", "other"):
        ls = [l for l in legs if l["label"] == label]
        settled = [l for l in ls if l["successful"]]
        amounts = sorted(Decimal(str(l["amount"])) for l in settled
                         if l["asset"] in STABLECOINS)
        by_label[label] = {
            "legs": len(ls), "settled": len(settled),
            "failed": len(ls) - len(settled),
            "failure_rate": round((len(ls) - len(settled)) / len(ls), 4) if ls else 0.0,
            "settled_per_day_run_rate": per_day(len(settled)),
            "stablecoin_volume_settled": str(sum(amounts, Decimal(0))),
            "stablecoin_amount_p50": pct(amounts, 0.5),
            "stablecoin_amount_p90": pct(amounts, 0.9),
            "unique_payers": len({l["from"] for l in settled if l["from"]}),
            "unique_merchants": len({l["to"] for l in settled if l["to"]}),
            "unique_facilitators": len({l["facilitator"] for l in settled if l["facilitator"]}),
        }

    def repeat_actors(key, labels=("likely_x402", "possible_agent")):
        c = Counter(l[key] for l in legs
                    if l["successful"] and l["label"] in labels and l.get(key))
        vol = defaultdict(Decimal)
        for l in legs:
            if l["successful"] and l["label"] in labels and l.get(key) \
                    and l["asset"] in STABLECOINS:
                vol[l[key]] += Decimal(str(l["amount"]))
        return [{"account": a, "settlements": n,
                 "stablecoin_volume": str(vol.get(a, Decimal(0)))}
                for a, n in c.most_common(10) if n >= 2], \
               sum(1 for n in c.values() if n >= 2), len(c)

    fac_top, fac_repeat, fac_total = repeat_actors("facilitator")
    mer_top, mer_repeat, mer_total = repeat_actors("to")
    pay_top, pay_repeat, pay_total = repeat_actors("from")
    micro = [l for l in legs if l["successful"] and l["asset"] in STABLECOINS
             and Decimal(str(l["amount"])) <= 1]
    return {
        "product": "OrbitReceipt Market Scan",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "operations_scanned": len(ops),
        "payment_legs": len(legs),
        "window": {"from": times[0] if times else None,
                   "to": times[-1] if times else None,
                   "seconds": window_s},
        "by_label": by_label,
        "stablecoin_micropayments_le_1": {
            "settled_legs": len(micro),
            "per_day_run_rate": per_day(len(micro)),
            "volume": str(sum((Decimal(str(l["amount"])) for l in micro), Decimal(0))),
        },
        "repeat_actors_agent_signal": {
            "facilitators": {"unique": fac_total, "repeat_ge2": fac_repeat, "top": fac_top},
            "merchants": {"unique": mer_total, "repeat_ge2": mer_repeat, "top": mer_top},
            "payers": {"unique": pay_total, "repeat_ge2": pay_repeat, "top": pay_top},
        },
        "honest_limits": [
            "Labels are heuristic signal with reasons, not proof a payment was x402/MPP.",
            "Run-rates extrapolate one recent window; agent traffic is bursty.",
            "These actors use Stellar payment rails; they are not OrbitReceipt users.",
            "OrbitReceipt claims zero known external users until one integrates publicly.",
        ],
    }


def sample_day(network, samples=12, step_ledgers=1440, per_sample=3000):
    """Sample one ledger every ~2h across the last ~24h (1440 ledgers ~ 2h
    at ~5s/ledger) so daily estimates rest on a day, not a 100s burst."""
    latest = fetch(f"{HORIZON[network]}/ledgers?order=desc&limit=1")
    seq = latest["_embedded"]["records"][0]["sequence"]
    rows = []
    for k in range(samples):
        s = seq - k * step_ledgers
        ops, url = [], (f"{HORIZON[network]}/ledgers/{s}/operations"
                        f"?limit=200&include_failed=true")
        while len(ops) < per_sample and url:
            page = fetch(url)
            recs = page["_embedded"]["records"]
            if not recs:
                break
            ops += recs
            url = page.get("_links", {}).get("next", {}).get("href")
        rep = analyze(ops[:per_sample])
        rows.append({
            "ledger": s,
            "window_to": rep["window"]["to"],
            "operations": rep["operations_scanned"],
            "payment_legs": rep["payment_legs"],
            "likely_x402_settled": rep["by_label"]["likely_x402"]["settled"],
            "possible_agent_settled": rep["by_label"]["possible_agent"]["settled"],
            "stablecoin_micro_le_1": rep["stablecoin_micropayments_le_1"]["settled_legs"],
        })
    ledgers_per_day = 86400 / 5  # ~5s ledger close, stated assumption

    def daily(key):
        vals = [r[key] for r in rows]
        return {"per_sample_min": min(vals), "per_sample_max": max(vals),
                "per_sample_mean": round(sum(vals) / len(vals), 2),
                "est_per_day": round(sum(vals) / len(vals) * ledgers_per_day)}
    return {"samples": rows, "assumed_ledger_seconds": 5,
            "daily_estimates": {k: daily(k) for k in
                                ("likely_x402_settled", "possible_agent_settled",
                                 "stablecoin_micro_le_1", "payment_legs")}}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--network", choices=HORIZON, default="mainnet")
    ap.add_argument("--limit", type=int, default=20000)
    ap.add_argument("--sample-day", action="store_true",
                    help="also sample 12 ledgers spread over ~24h")
    ap.add_argument("--out", default=None, help="also write JSON report here")
    args = ap.parse_args()
    report = analyze(scan_ops(args.network, args.limit))
    if args.sample_day:
        report["sampled_day"] = sample_day(args.network)
    report["network"] = args.network
    text = json.dumps(report, indent=2)
    if args.out:
        with open(args.out, "w") as f:
            f.write(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
