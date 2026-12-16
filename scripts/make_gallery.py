#!/usr/bin/env python3
"""Build a gallery of real third-party mainnet receipts.

Scans recent Horizon operations with the observatory aggregation
(verifier/observatory.py `summarize`, same paging as `observatory.scan`),
collects settled transactions whose best payment leg carries an
x402/agent signal (`likely_x402` first, then `possible_agent`), verifies
each one through the SDK (`verifier/sdk.py verify_receipt`), and writes:

    docs/gallery.json   machine-readable entries + full receipts
    docs/GALLERY.md     human table + honest differentiation

Labels are heuristic signals, never proof of x402 (and nothing here
claims MPP coverage). The label shown per entry is the receipt's own
classification (whole-transaction leg count), which can differ from the
observatory's per-operation scan counts. Multi-leg `likely_x402`
transactions (usually swap/routing-shaped) are capped and flagged,
because a dust leg inside a swap is the weakest form of the signal.

Stdlib only, read-only against Horizon. No keys, no signing.

    python3 scripts/make_gallery.py [--network mainnet] [--limit 2000]
                                    [--max-limit 10000] [--target 8]

The scan starts at --limit operations and extends in 2000-op chunks up
to --max-limit until at least 3 distinct likely_x402 candidate txs are
in the window, so a thin window widens instead of quietly downgrading.
"""
import argparse
import datetime
import json
import os
import sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "verifier"))
from observatory import summarize          # noqa: E402
from orbit_receipt import HORIZON, fetch, payment_legs, classify_leg  # noqa: E402
from sdk import verify_receipt             # noqa: E402

MAX_MULTI_LEG_LIKELY = 2   # swap-shaped likely_x402 entries allowed per gallery
MAX_PER_FACILITATOR = 2    # diversity caps, relaxed if the target is unmet
MAX_PER_MERCHANT = 2
MAX_PER_PAYER = 2
MIN_LIKELY_CANDIDATES = 3  # extend the scan window until this many likely txs
MAX_VERIFY_ATTEMPTS = 60


def fetch_ops(network, want, ops=None, url=None):
    """Page recent Horizon operations, mirroring observatory.scan().

    Resumable: pass back the returned (ops, url) to extend the window
    without re-fetching pages already seen.
    """
    ops = list(ops or [])
    if url is None and not ops:
        url = f"{HORIZON[network]}/operations?order=desc&limit=200&include_failed=true"
    while len(ops) < want and url:
        page = fetch(url)
        ops += page["_embedded"]["records"]
        url = page.get("_links", {}).get("next", {}).get("href")
    return ops[:want], url


def candidates(ops):
    """Settled txs whose best leg signals likely_x402 / possible_agent.

    Legs are grouped per transaction and classified with the whole-tx
    leg count, matching what build_receipt() will say later, so the
    scan view and the receipt view agree on the label.
    """
    by_tx = defaultdict(list)
    for op in ops:
        if not op.get("transaction_successful", True):
            continue
        for leg in payment_legs([op]):
            if leg["amount"] is None or not leg.get("from") or not leg.get("to"):
                continue
            if leg["from"] == leg["to"]:
                continue  # self-transfer: no payer/merchant story to tell
            by_tx[op["transaction_hash"]].append(
                dict(leg, source_account=op.get("source_account"),
                     created_at=op.get("created_at")))
    out = []
    for order, (tx_hash, legs) in enumerate(by_tx.items()):
        scored = [(classify_leg(leg, leg["source_account"], len(legs)), leg)
                  for leg in legs]
        scored = [(c, leg) for c, leg in scored if c["label"] != "other"]
        if not scored:
            continue
        classification, leg = max(scored, key=lambda cl: cl[0]["score"])
        out.append({"tx_hash": tx_hash, "order": order, "legs_in_tx": len(legs),
                    "leg": leg, "classification": classification,
                    "created_at": leg.get("created_at")})
    out.sort(key=rank_key)
    return out


def rank_key(cand):
    """Clean x402 shape first; multi-leg likely_x402 last among likely."""
    leg, label = cand["leg"], cand["classification"]["label"]
    single = cand["legs_in_tx"] == 1
    gg = leg["from"].startswith("G") and leg["to"].startswith("G")
    sponsored = bool(leg.get("source_account")) and leg["source_account"] != leg["from"]
    if label == "likely_x402":
        tier = 0 if (single and gg and sponsored) else 1 if single else 2
    else:  # possible_agent
        tier = 3 if (single and gg and sponsored) else 4 if (single and gg) \
            else 5 if single else 6
    return (tier, -cand["classification"]["score"], cand["order"])


def best_receipt_leg(receipt):
    legs = [leg for leg in receipt["payment_legs"]
            if leg.get("amount") is not None and leg.get("from") and leg.get("to")
            and leg["from"] != leg["to"]]
    if not legs:
        return None
    return max(legs, key=lambda leg: (
        leg["classification"]["score"],
        leg["from"].startswith("G") and leg["to"].startswith("G")))


def shape_notes(receipt, leg, facilitator):
    """Context the classifier reasons do not already say."""
    notes = []
    n = len([l for l in receipt["payment_legs"] if l.get("amount") is not None])
    if n > 1:
        notes.append(f"{n} payment legs (multi-leg, swap/routing-like; weakest signal)")
    if not leg["from"].startswith("G"):
        notes.append("payer is a contract (C) address")
    if not leg["to"].startswith("G"):
        notes.append("merchant is a contract (C) address")
    if facilitator and leg["type"] != "soroban_transfer":
        notes.append("facilitator-sponsored source on a classic payment "
                     "(classifier awards facilitator points only for SEP-41)")
    if facilitator and facilitator == leg["to"]:
        notes.append("facilitator is also the merchant")
    if not facilitator:
        notes.append("self-sponsored (tx source == payer)")
    return notes


def build_entry(receipt, network):
    leg = best_receipt_leg(receipt)
    if leg is None or receipt["verdict"] != "SETTLED":
        return None
    label = leg["classification"]["label"]
    if label not in ("likely_x402", "possible_agent"):
        return None
    facilitator = receipt["source_account"] \
        if receipt["source_account"] != leg["from"] else None
    return {
        "tx_hash": receipt["tx_hash"],
        "ledger": receipt["ledger"],
        "created_at": receipt["created_at"],
        "amount": leg["amount"],
        "asset": leg["asset"],
        "asset_issuer": leg.get("asset_issuer"),
        "payer": leg["from"],
        "merchant": leg["to"],
        "facilitator": facilitator,
        "label": label,
        "score": leg["classification"]["score"],
        "reasons": leg["classification"]["reasons"],
        "shape": shape_notes(receipt, leg, facilitator),
        "verdict": receipt["verdict"],
        "receipt_sha256": receipt["receipt_sha256"],
        "explorer_url": f"https://stellar.expert/explorer/{network}/tx/{receipt['tx_hash']}",
        "reverify_command":
            f"python3 verifier/orbit_receipt.py {receipt['tx_hash']} --network {network}",
        "receipt": receipt,
    }


def select(cands, network, target):
    """Verify candidates in rank order until `target` entries are kept.

    Pass 1 enforces diversity caps and the multi-leg likely cap;
    later passes relax them rather than return a short gallery.
    """
    kept, attempts = [], 0
    verified = {}  # tx_hash -> entry or None, so relaxing caps is free
    for relax in (0, 1, 2):
        for cand in cands:
            if len(kept) >= target:
                return kept
            tx = cand["tx_hash"]
            if any(e["tx_hash"] == tx for e in kept):
                continue
            if tx not in verified:
                if attempts >= MAX_VERIFY_ATTEMPTS:
                    return kept
                attempts += 1
                try:
                    verified[tx] = build_entry(verify_receipt(tx, network=network), network)
                except Exception as exc:  # Horizon hiccup on one tx: skip, keep going
                    print(f"skip {tx[:12]}...: {exc}", file=sys.stderr)
                    verified[tx] = None
            entry = verified[tx]
            if entry is None:
                continue
            if relax < 2 and entry["label"] == "likely_x402" \
                    and len(entry["receipt"]["payment_legs"]) > 1 \
                    and sum(1 for e in kept if e["label"] == "likely_x402"
                            and len(e["receipt"]["payment_legs"]) > 1) \
                    >= MAX_MULTI_LEG_LIKELY:
                continue
            if relax < 1:
                if entry["facilitator"] and Counter(
                        e["facilitator"] for e in kept)[entry["facilitator"]] \
                        >= MAX_PER_FACILITATOR:
                    continue
                if Counter(e["merchant"] for e in kept)[entry["merchant"]] \
                        >= MAX_PER_MERCHANT:
                    continue
                if Counter(e["payer"] for e in kept)[entry["payer"]] \
                        >= MAX_PER_PAYER:
                    continue
            kept.append(entry)
    return kept


def short(addr):
    return f"{addr[:6]}…{addr[-4:]}" if addr else "—"


def render_md(gallery):
    scan, counts = gallery["scan"], gallery["counts"]
    lines = [
        "# OrbitReceipt gallery — real third-party mainnet receipts",
        "",
        f"Generated {gallery['generated_at']} by `scripts/make_gallery.py` "
        f"from a live {gallery['network']} Horizon scan of "
        f"{scan['operations_scanned']} recent operations "
        f"({scan['payment_legs']} payment legs, {scan['settled_legs']} settled / "
        f"{scan['failed_legs']} failed). None of these transactions was created "
        "by this project — its own proofs are on testnet; these are payer / "
        "merchant / facilitator accounts observed on mainnet.",
        "",
        f"**Gallery: {counts['total']} settled receipts — "
        f"{counts['likely_x402']} `likely_x402`, {counts['possible_agent']} "
        "`possible_agent`.** Labels are heuristic signals with reasons, "
        "**not proof** that a payment was x402, and this gallery makes "
        "**no MPP claim**. The scan window itself contained "
        f"{scan['likely_x402_legs']} `likely_x402` legs and "
        f"{scan['possible_agent_legs']} `possible_agent` legs by the "
        "observatory's per-operation view; entry labels below are the "
        "receipt's whole-transaction view, and clean single-leg shape is "
        "ranked ahead of multi-leg (swap-shaped) signal, which is capped "
        f"at {MAX_MULTI_LEG_LIKELY} entries and flagged in its row.",
        "",
        "| # | Tx | Ledger | Amount | Payer → Merchant | Facilitator | Label + reasons | Verdict | receipt_sha256 | Re-verify |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for i, e in enumerate(gallery["entries"], 1):
        reasons = "<br>".join(e["reasons"] + e["shape"])
        lines.append(
            f"| {i} | [{e['tx_hash'][:8]}…{e['tx_hash'][-6:]}]({e['explorer_url']}) "
            f"| {e['ledger']} | {e['amount']} {e['asset']} "
            f"| `{short(e['payer'])}` → `{short(e['merchant'])}` "
            f"| {('`' + short(e['facilitator']) + '`') if e['facilitator'] else '— (self-sponsored)'} "
            f"| **{e['label']}** (score {e['score']})<br>{reasons} "
            f"| {e['verdict']} | `{e['receipt_sha256'][:10]}…` "
            f"| `{e['reverify_command']}` |")
    lines += [
        "",
        "Full addresses, issuers, and the complete canonical receipt behind "
        "each `receipt_sha256` are in [`gallery.json`](gallery.json). "
        "Re-running a re-verify command must reproduce the same verdict and "
        "`receipt_sha256`; if it does not, the gallery row is wrong, not "
        "the chain.",
        "",
        "## Why not just an explorer? Why not a guard tool?",
        "",
        "| Question | OrbitReceipt | Block explorer | Guard-style tool (e.g. Nirium-guard category) |",
        "|---|---|---|---|",
        "| What does it answer? | Did this agent payment settle as authorized — and can anyone re-check that verdict? | What raw operations happened in this tx? | Should *my* agent be allowed to sign this payment? |",
        "| Scope | Public observatory across facilitators/merchants: who is actually getting paid, settled vs failed, agent-signal split | Every tx, undifferentiated; no x402/agent view | One operator's own wallet/agent, private by design |",
        "| Timing | Preflight GO/NO-GO before signing **and** receipt verdict after settlement | After the fact, display only | Before signing, for its own agent only |",
        "| Challenge binding | Binds settlement to the captured HTTP 402 challenge (amount to the atomic unit, payTo, asset/issuer, network, scheme) → BOUND / MISMATCH | Does not know the 402 challenge the payment was meant to satisfy | Checks the payment it is about to sign, not a third party's settled tx against its challenge |",
        "| Policy | Asset-aware caps + payTo allowlist in the receipt verdict (SETTLED / FAILED / POLICY_BREACH), reproducible by anyone | No policy concept | Own policy, enforced privately; no public reproducible verdict |",
        "| Permanence | Canonical receipt JSON → SHA-256 anchored on Soroban, read back via CLI/web; disputes check the anchor, not a screenshot | Page can be re-read, but keeps no anchored verdict | Logs stay with the operator |",
        "| Honest limits | Read-only: cannot block, sign, or custody anything; labels are signal, not proof; no MPP claim; anchor is a reporter's claim anyone can re-verify, not an oracle | Broader raw coverage than OrbitReceipt; the gallery links to it rather than replacing it | Can actually stop its own agent before signing — OrbitReceipt cannot, and does not pretend to |",
        "",
        "In short: an explorer shows a transfer, a guard protects one "
        "operator's agent before signing, and OrbitReceipt is the public, "
        "cross-facilitator layer after settlement — observatory + "
        "challenge↔settlement binding + anchored, re-verifiable receipt + "
        "preflight — for payments neither party needs to take on trust.",
        "",
        "## Regenerate",
        "",
        "```sh",
        f"python3 scripts/make_gallery.py --network {gallery['network']} "
        f"--target {counts['total']}  # scan widens past 2000 ops while "
        "likely_x402 candidates are scarce (this run: "
        f"{scan['operations_scanned']} ops)",
        "```",
        "",
        "Selection: settled only, self-transfers excluded, clean "
        "single-leg G→G facilitator-sponsored shape ranked first, "
        f"diversity caps {MAX_PER_FACILITATOR}/facilitator, "
        f"{MAX_PER_MERCHANT}/merchant, {MAX_PER_PAYER}/payer "
        "(relaxed only if the window is thin), "
        "every entry verified through `sdk.verify_receipt` before it is "
        "written. A thin window yields more `possible_agent` rows and "
        "says so in the counts above — it never upgrades a label.",
        "",
    ]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--network", choices=HORIZON, default="mainnet")
    ap.add_argument("--limit", type=int, default=2000,
                    help="initial Horizon operations to scan (200/page)")
    ap.add_argument("--max-limit", type=int, default=10000,
                    help="extend the window up to this many ops while "
                         "likely_x402 candidates are scarce")
    ap.add_argument("--target", type=int, default=8, help="gallery entries to collect (5-10)")
    ap.add_argument("--out-dir", default=os.path.join(ROOT, "docs"))
    args = ap.parse_args()

    ops, url, want = [], None, args.limit
    while True:
        ops, url = fetch_ops(args.network, want, ops, url)
        cands = candidates(ops)
        likely = sum(1 for c in cands
                     if c["classification"]["label"] == "likely_x402")
        print(f"scan: {len(ops)} ops, {len(cands)} candidate txs, "
              f"{likely} likely_x402", file=sys.stderr)
        if likely >= MIN_LIKELY_CANDIDATES or want >= args.max_limit or not url:
            break
        want = min(args.max_limit, want + 2000)
    report = summarize(ops)
    entries = select(cands, args.network, args.target)
    if len(entries) < 5:
        print(f"only {len(entries)} qualifying settled txs in {len(ops)} ops; "
              "raise --limit", file=sys.stderr)
        return 1
    counts = Counter(e["label"] for e in entries)
    gallery = {
        "product": "OrbitReceipt Gallery",
        "generated_at": datetime.datetime.now(datetime.timezone.utc)
                        .strftime("%Y-%m-%dT%H:%M:%SZ"),
        "network": args.network,
        "scan": {
            "operations_scanned": report["operations_scanned"],
            "payment_legs": report["payment_legs"],
            "settled_legs": report["settled_legs"],
            "failed_legs": report["failed_legs"],
            "likely_x402_legs": report["agent_signal"]["likely_x402_legs"],
            "possible_agent_legs": report["agent_signal"]["possible_agent_legs"],
            "candidate_txs": len(cands),
            "note": "Scan label counts are the observatory per-operation view; "
                    "entry labels are the receipt whole-transaction view.",
        },
        "counts": {"total": len(entries),
                   "likely_x402": counts.get("likely_x402", 0),
                   "possible_agent": counts.get("possible_agent", 0)},
        "honest_scope": [
            "Labels are heuristic signals with reasons, not proof of x402.",
            "No MPP claim is made anywhere in this gallery.",
            "Entries are mainnet transactions observed live; none was created "
            "by this project (its proofs are testnet).",
            "Multi-leg likely_x402 rows are swap/routing-shaped and are the "
            "weakest signal in the gallery; they are capped and flagged.",
        ],
        "entries": entries,
    }
    os.makedirs(args.out_dir, exist_ok=True)
    with open(os.path.join(args.out_dir, "gallery.json"), "w") as f:
        json.dump(gallery, f, indent=2)
        f.write("\n")
    with open(os.path.join(args.out_dir, "GALLERY.md"), "w") as f:
        f.write(render_md(gallery))
    print(f"gallery: {len(entries)} entries "
          f"({gallery['counts']['likely_x402']} likely_x402, "
          f"{gallery['counts']['possible_agent']} possible_agent) from "
          f"{len(ops)} {args.network} ops -> "
          f"{os.path.join(args.out_dir, 'gallery.json')}, "
          f"{os.path.join(args.out_dir, 'GALLERY.md')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
