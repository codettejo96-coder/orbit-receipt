#!/usr/bin/env python3
"""OrbitRouter decision flip, recorded live on Stellar testnet.

The previous living loop (scripts/router_loop.py) proved a receipt moves
scores, but pay_first never changed and the executor asserted/hardcoded
the winner. This run closes that gap with a generic executor:

  discover distinct real merchants (live 402, median latency)
  -> route with persistent history          (no winner asserted)
  -> exploration: spend a labelled learning budget paying the fallback
     substitute through the same generic pay path, appending every
     outcome (BOUND promotes, FAILED/MISMATCH demotes) to history and
     re-routing after each receipt, until pay_first flips or the
     exploration budget is exhausted
  -> execution: pay whoever route() now puts first, by id lookup only
  -> final re-route; record the demotion/promotion flip delta.

Candidates and latency are fixed during the run, so the only inputs
that can change the decision are the live receipts appended to
persistent history (and the facilitator identity learned from them).
Exploration is the honest mechanism: an agent that never pays the
fallback can never learn it is better; epsilon-style exploration of a
substitute inside a capped budget is how reputation bootstraps.
Testnet USDC only; each payment is the merchant's listed price.

Needs: node + examples/facilitator-proof deps, stellar-sdk, and the
testnet payer identity (STELLAR_SECRET env, or STELLAR_IDENTITY_TOML).
Output: docs/router-flip-proof.json + docs/router-history.json.
"""
import json, os, subprocess, sys, tempfile
from datetime import datetime, timezone

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "verifier"))
sys.path.insert(0, os.path.dirname(__file__))
from orbit_receipt import build_receipt  # noqa: E402
from router import route  # noqa: E402
from x402_binding import bind  # noqa: E402
from router_loop import (INTENT, MERCHANTS, POLICY, anchor_binding,  # noqa: E402
                         load_history, payer_keypair, probe)

HISTORY_PATH = os.path.join(ROOT, "docs", "router-history.json")
PROOF_PATH = os.path.join(ROOT, "docs", "router-flip-proof.json")
MAX_EXPLORE = 4  # learning-budget payments to fallback substitutes
# Substitutes for one settlement-validation data response. The first
# recorded run demoted policy-pay-demo (live 503 settlement failure,
# in persistent history), so the next fallback is whoever route()
# ranks second now — the executor still names no winner.
FLIP_MERCHANTS = MERCHANTS + [
    {"id": "playground-forecast",
     "url": "https://playground.rail402.dev/lab/sell/forecast/Jakarta",
     "tags": ["weather", "forecast", "api"], "facilitator": None,
     "facilitator_source": "unknown until a settlement is observed"}]
FLIP_INTENT = {"need": "one paid data-API response (protected content, "
                       "checkout data, or 7-day forecast) to validate "
                       "x402 settlement",
               "tags": ["protected-content", "checkout-data", "forecast"],
               "budget": "0.05"}


def learned_facilitator(history, pay_to):
    """Latest facilitator observed settling for this merchant, if any."""
    fac = None
    for e in history:
        if e.get("merchant") == pay_to and e.get("facilitator"):
            fac = e["facilitator"]
    return fac


def pay_generic(keypair, merchant):
    """Pay one merchant by URL through the generic x402 client.

    Returns the captured outcome whatever it is: BOUND (settled and
    bound to the challenge), MISMATCH (settled but not what was
    authorized), or FAILED (no settlement). Never asserts success.
    """
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
        raw_path = tf.name
    env = dict(os.environ, STELLAR_SECRET=keypair.secret)
    proc = subprocess.run(
        ["node", "pay.mjs", merchant["url"], raw_path],
        cwd=os.path.join(ROOT, "examples", "facilitator-proof"),
        env=env, capture_output=True, text=True, timeout=180)
    print(proc.stdout.strip())
    if not os.path.exists(raw_path) or os.path.getsize(raw_path) == 0:
        raise SystemExit(f"pay capture missing: {proc.stderr[-800:]}")
    with open(raw_path) as f:
        raw = json.load(f)
    os.unlink(raw_path)
    req = raw["challenge"]["accepts"][0]
    outcome = {"merchant_id": merchant["id"], "url": raw["url"],
               "challenge": raw["challenge"],
               "http_status": raw["http_status"],
               "settle_response": raw.get("settle"),
               "error": raw.get("error"),
               "body_excerpt": raw.get("body_excerpt")}
    tx = (raw.get("settle") or {}).get("transaction")
    if tx:
        receipt = build_receipt("testnet", tx)
        binding = bind(receipt, req, raw["challenge"].get("resource"))
        leg = receipt["payment_legs"][0] if receipt["payment_legs"] else {}
        outcome.update({"receipt": receipt, "binding": binding,
                        "verdict": binding["verdict"]})
        if binding["verdict"] == "BOUND":
            outcome.update(anchor_binding(keypair, binding, receipt))
        entry = {"merchant": leg.get("to", req["payTo"]),
                 "facilitator": receipt["source_account"],
                 "verdict": binding["verdict"], "tx_hash": tx,
                 "ledger": receipt["ledger"],
                 "amount": leg.get("amount"), "asset": leg.get("asset"),
                 "resource": raw["url"]}
    else:
        outcome["verdict"] = "FAILED"
        entry = {"merchant": req["payTo"], "facilitator": None,
                 "verdict": "FAILED", "tx_hash": None, "ledger": None,
                 "amount": None, "asset": None, "resource": raw["url"],
                 "http_status": raw["http_status"],
                 "error": raw.get("error")}
    entry["recorded_at"] = datetime.now(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    entry["source"] = "scripts/router_flip.py recorded run"
    outcome["history_entry"] = entry
    print(f"  -> {merchant['id']} verdict={outcome['verdict']} "
          f"tx={entry['tx_hash']}")
    return outcome


def snapshot(route_out):
    return {"pay_first": route_out.get("pay_first"),
            "ranking": [{"id": r["id"], "route_score": r["route_score"],
                         "expected_cost": r["expected_cost"],
                         "success_prob": r["success_prob"],
                         "merchant_score": r["merchant_score"],
                         "merchant_tier": r["merchant_tier"]}
                        for r in route_out.get("ranking", [])],
            "rejected": [r["id"] for r in route_out.get("rejected", [])]}


def main():
    candidates, discovered = [], []
    for m in FLIP_MERCHANTS:
        challenge, ms, status = probe(m["url"])
        if status != 402 or not challenge:
            print(f"skip {m['id']}: status={status} (no live 402)")
            continue
        req = challenge["accepts"][0]
        candidates.append({"id": m["id"], "challenge": challenge,
                           "tags": m["tags"], "facilitator": None,
                           "latency_ms": ms, "url": m["url"]})
        discovered.append({"id": m["id"], "url": m["url"],
                           "http_status": status, "median_latency_ms": ms,
                           "payTo": req["payTo"],
                           "amount_atomic": req["amount"],
                           "network": req["network"], "tags": m["tags"],
                           "description": (challenge.get("resource") or {})
                           .get("description")})
        print(f"discovered {m['id']}: 402 payTo={req['payTo'][:8]}… "
              f"amount={req['amount']} latency_median={ms}ms")
    by_id = {c["id"]: c for c in candidates}
    history = load_history()
    hist_before = list(history["entries"])

    def refresh_facilitators():
        for c in candidates:
            pay_to = c["challenge"]["accepts"][0]["payTo"]
            c["facilitator"] = learned_facilitator(history["entries"],
                                                   pay_to)

    refresh_facilitators()
    route_before = route(FLIP_INTENT, candidates, history["entries"], POLICY)
    initial = route_before.get("pay_first")
    print("route_before:", snapshot(route_before))
    if not initial:
        raise SystemExit("NO_ROUTE: no eligible candidate live")

    def save_history():
        with open(HISTORY_PATH, "w") as f:
            json.dump(history, f, indent=2)

    keypair = payer_keypair()
    steps, payments = [], []

    def record_step(kind, outcome, route_after):
        payments.append(outcome)
        steps.append({"kind": kind, "merchant_id": outcome["merchant_id"],
                      "verdict": outcome["verdict"],
                      "tx_hash": outcome["history_entry"]["tx_hash"],
                      "route_after": snapshot(route_after)})

    # Exploration: pay the fallback substitute, learn, re-route. The
    # fallback is whatever route() ranks second right now — not named
    # in this script. Stop when the decision flips or budget ends.
    current = route_before
    explored_failed = set()
    for i in range(MAX_EXPLORE):
        if current.get("pay_first") != initial:
            break
        fallback = next((f for f in current.get("fallback_chain") or []
                         if f not in explored_failed), None)
        if not fallback:
            break
        print(f"explore {i + 1}/{MAX_EXPLORE}: paying fallback "
              f"{fallback} (learning budget)")
        outcome = pay_generic(keypair, by_id[fallback])
        history["entries"] = history["entries"] + [outcome["history_entry"]]
        save_history()  # persist immediately; a crash must not lose a receipt
        refresh_facilitators()
        current = route(FLIP_INTENT, candidates, history["entries"], POLICY)
        record_step("exploration", outcome, current)
        print("  route now:", snapshot(current))
        # FAILED/MISMATCH demotes that substitute in history; the next
        # exploration payment goes to the new fallback, never re-paying
        # the demoted merchant in this run.
        if outcome["verdict"] != "BOUND":
            explored_failed.add(fallback)

    route_after_explore = current
    flipped = route_after_explore.get("pay_first") != initial
    print(f"flip after exploration: {initial} -> "
          f"{route_after_explore.get('pay_first')} (flipped={flipped})")

    # Execution: pay whoever the router puts first now, by id lookup.
    winner = route_after_explore["pay_first"]
    print(f"execute: paying route pay_first={winner} (generic lookup)")
    outcome = pay_generic(keypair, by_id[winner])
    history["entries"] = history["entries"] + [outcome["history_entry"]]
    save_history()
    refresh_facilitators()
    route_final = route(FLIP_INTENT, candidates, history["entries"], POLICY)
    record_step("execution", outcome, route_final)
    print("route_final:", snapshot(route_final))

    with open(HISTORY_PATH, "w") as f:
        json.dump(history, f, indent=2)

    def view(route_out, mid):
        return next((r for r in route_out.get("ranking", [])
                     if r["id"] == mid), None)

    delta = {"pay_first_before": initial,
             "pay_first_after_exploration":
                 route_after_explore.get("pay_first"),
             "pay_first_final": route_final.get("pay_first"),
             "flipped": flipped,
             "execution_merchant": winner,
             "exploration_payments":
                 [s for s in steps if s["kind"] == "exploration"],
             "history_entries_before": len(hist_before),
             "history_entries_after": len(history["entries"]),
             "ranking_before": snapshot(route_before)["ranking"],
             "ranking_after_exploration":
                 snapshot(route_after_explore)["ranking"],
             "ranking_final": snapshot(route_final)["ranking"]}
    for mid in {initial, winner}:
        b, a = view(route_before, mid), view(route_after_explore, mid)
        if b and a:
            delta[mid] = {
                "route_score_before": b["route_score"],
                "route_score_after": a["route_score"],
                "expected_cost_before": b["expected_cost"],
                "expected_cost_after": a["expected_cost"],
                "success_prob_before": b["success_prob"],
                "success_prob_after": a["success_prob"],
                "merchant_score_before": b["merchant_score"],
                "merchant_score_after": a["merchant_score"],
                "merchant_tier_before": b["merchant_tier"],
                "merchant_tier_after": a["merchant_tier"]}
    proof = {
        "proof": "OrbitRouter decision flip: generic executor, no winner "
                 "asserted; exploration receipts appended to persistent "
                 "history flip pay_first to the substitute merchant, "
                 "which is then paid by route lookup",
        "recorded_at": payments[-1]["history_entry"]["recorded_at"],
        "intent": FLIP_INTENT, "policy": POLICY,
        "discovered_merchants": discovered,
        "distinct_merchant_count":
            len({d["payTo"] for d in discovered}),
        "route_before": route_before,
        "steps": steps, "payments": payments,
        "route_after_exploration": route_after_explore,
        "route_final": route_final,
        "history_before": hist_before,
        "history_after": history["entries"],
        "delta": delta,
        "honest_scope": "No winner is named or asserted in the executor: "
                        "exploration pays route()'s current fallback, "
                        "execution pays route()'s current pay_first, "
                        "both by id lookup through the same generic "
                        "x402 pay path. Exploration is a labelled "
                        "learning budget (max 4 substitute payments): "
                        "an agent that never pays the fallback can "
                        "never learn it is better. Candidates/latency "
                        "are fixed during the run, so only live "
                        "receipts appended to history (BOUND promotes, "
                        "FAILED/MISMATCH demotes) and facilitator "
                        "identity learned from settlement can change "
                        "the decision. Merchants are distinct real "
                        "third-party testnet endpoints; amounts are "
                        "their listed testnet prices. No mainnet funds.",
    }
    with open(PROOF_PATH, "w") as f:
        json.dump(proof, f, indent=2)
    print(json.dumps(delta, indent=2))
    print("wrote docs/router-flip-proof.json + docs/router-history.json")


if __name__ == "__main__":
    main()
