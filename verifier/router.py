#!/usr/bin/env python3
"""OrbitRouter — the active agent layer on top of OrbitReceipt.

Old payment agents are blind: first 402 challenge wins, balance is the only
policy, failures are retried at the same merchant, and nobody learns from
settlement data. OrbitRouter renovates that loop:

  intent -> route -> pay (agent's own wallet) -> receipt -> reputation -> route better

Given an intent (what the agent needs, budget, tags) and candidate x402
challenges, it ranks merchants/facilitators by expected cost (price divided
by proven success probability), reputation earned from BOUND receipts,
tag fit (tepat sasaran), fee sponsorship and speed. It returns a payment
plan: who to pay first, the fallback chain, max attempts inside budget,
an idempotency key so retries never double-pay, and the saving versus the
old blind first-pay behaviour.

Motivation, both sides:
- Merchants/facilitators earn routing priority and badge tiers only from
  verified BOUND receipts; FAILED / POLICY_BREACH receipts demote them.
  Settling correctly is how a merchant wins the next transaction.
- Agents stop overpaying: expected-cost routing sends volume to the
  cheapest reliable endpoint, so price + reliability compete openly.

Zero dependencies, Decimal money, read-only. Signing stays with the agent.
"""
import hashlib, json, sys
from decimal import Decimal
from preflight import preflight

# Reputation deltas per verified receipt outcome.
DELTAS = {"BOUND": 3.0, "SETTLED": 1.0, "FAILED": -4.0,
          "POLICY_BREACH": -6.0, "MISMATCH": -6.0}
TIERS = [(25, "ORBIT_GOLD"), (10, "ORBIT_SILVER"), (3, "ORBIT_BRONZE"),
         (0, "UNRANKED")]


def reputation(history):
    """history: [{merchant, facilitator, verdict, age_days?}] -> scores.
    Recent receipts weigh more (30-day half-life)."""
    scores = {}
    for h in history or []:
        delta = DELTAS.get(h.get("verdict"), 0.0)
        if not delta:
            continue
        weight = 0.5 ** (float(h.get("age_days", 0)) / 30.0)
        for role in ("merchant", "facilitator"):
            acct = h.get(role)
            if acct:
                s = scores.setdefault(acct, {"score": 0.0, "bound": 0,
                                             "settled": 0, "failed": 0})
                s["score"] += delta * weight
                if h["verdict"] == "BOUND":
                    s["bound"] += 1
                elif h["verdict"] == "SETTLED":
                    s["settled"] += 1
                else:
                    s["failed"] += 1
    for s in scores.values():
        total = s["bound"] + s["settled"] + s["failed"]
        # Laplace-smoothed success probability: unknown actors start neutral.
        s["success_prob"] = (s["bound"] + s["settled"] + 2) / (total + 4)
        s["tier"] = next((t for floor, t in TIERS if s["score"] >= floor),
                         "DEMOTED")
        s["score"] = round(s["score"], 2)
    return scores


def _candidate_view(cand, intent, scores, policy):
    ch = cand.get("challenge") or {}
    pf = preflight(ch, caps=policy.get("caps"), allowlist=policy.get("allowlist"))
    req = pf.get("requirements") or {}
    merchant = req.get("payTo") or cand.get("merchant")
    facilitator = cand.get("facilitator")
    m = scores.get(merchant, {})
    f = scores.get(facilitator, {})
    success = m.get("success_prob", 0.5)
    if f:
        success = (success + f["success_prob"]) / 2
    price = Decimal(pf["amount_human"]) if pf.get("amount_human") else None
    expected = (price / Decimal(str(round(success, 4)))) if price else None
    want = set(intent.get("tags") or [])
    have = set(cand.get("tags") or [])
    fit = (len(want & have) / len(want)) if want else 1.0
    return {"id": cand.get("id"), "resource": (ch.get("resource") or {}).get("url")
            or cand.get("resource"), "merchant": merchant,
            "facilitator": facilitator, "preflight": pf["verdict"],
            "preflight_reasons": pf["reasons"], "warnings": pf["warnings"],
            "price": str(price) if price is not None else None,
            "asset": pf.get("asset_code"), "success_prob": round(success, 4),
            "expected_cost": str(expected.quantize(Decimal("0.0000001")))
            if expected is not None else None,
            "tag_fit": round(fit, 3),
            "merchant_tier": m.get("tier", "UNRANKED"),
            "merchant_score": m.get("score", 0.0),
            "fees_sponsored": "FEES_NOT_SPONSORED payer also needs XLM for fees"
            not in pf["warnings"],
            "latency_ms": cand.get("latency_ms")}


def route(intent, candidates, history=None, policy=None):
    """Rank candidates and return an executable payment plan."""
    policy = policy or {}
    scores = reputation(history)
    views = [_candidate_view(c, intent, scores, policy) for c in candidates]
    eligible = [v for v in views if v["preflight"] == "GO"
                and v["expected_cost"] is not None and v["tag_fit"] > 0]
    rejected = [v for v in views if v not in eligible]
    if not eligible:
        return {"verdict": "NO_ROUTE", "reason": "no candidate passed "
                "preflight + tag fit", "rejected": rejected,
                "reputation": scores}
    # Score: expected cost 40, reliability 25, fit 20, speed/fees 15.
    # Cost points are proportional (40 * cheapest / cost), not a cliff:
    # a 1% expected-cost edge earns ~1% more cost points, so one learned
    # receipt can move a close ranking without a 40-point discontinuity.
    costs = [Decimal(v["expected_cost"]) for v in eligible]
    lo = min(costs)
    for v in eligible:
        cost_pts = 40.0 * float(lo / Decimal(v["expected_cost"]))
        lat = v["latency_ms"]
        speed_pts = 10.0 if lat is None else max(0.0, 10.0 - lat / 500.0)
        v["route_score"] = round(cost_pts + 25 * v["success_prob"]
                                 + 20 * v["tag_fit"] + speed_pts
                                 + (5.0 if v["fees_sponsored"] else 0.0), 2)
    eligible.sort(key=lambda v: -v["route_score"])
    best, blind = eligible[0], views[0]
    budget = Decimal(str(intent.get("budget", best["price"])))
    price = Decimal(best["price"])
    max_attempts = max(1, int(budget / price)) if price > 0 else 1
    idem = hashlib.sha256(json.dumps(
        {"intent": intent.get("need"), "resource": best["resource"],
         "merchant": best["merchant"], "price": best["price"]},
        sort_keys=True).encode()).hexdigest()[:32]
    saving = None
    if blind.get("expected_cost") and blind["id"] != best["id"]:
        b = Decimal(blind["expected_cost"])
        saving = {"vs_blind_first_pay_pct": round(
            float((b - Decimal(best["expected_cost"])) / b * 100), 1),
            "blind_candidate": blind["id"]}
    return {
        "verdict": "PAY", "pay_first": best["id"],
        "plan": {"merchant": best["merchant"], "facilitator": best["facilitator"],
                 "resource": best["resource"], "price": best["price"],
                 "asset": best["asset"], "expected_cost": best["expected_cost"],
                 "success_prob": best["success_prob"],
                 "max_attempts_in_budget": max_attempts,
                 "idempotency_key": idem,
                 "retry_rule": "same idempotency key; on FAILED receipt, "
                 "demote merchant and move to next fallback, never re-pay "
                 "a BOUND receipt"},
        "fallback_chain": [v["id"] for v in eligible[1:]],
        "ranking": eligible, "rejected": rejected, "saving": saving,
        "motivation": "merchants/facilitators earn routing priority + badge "
        "tiers (BRONZE 3 / SILVER 10 / GOLD 25) only from verified BOUND "
        "receipts; FAILED/POLICY_BREACH demotes. Correct settlement wins "
        "the next transaction.",
        "learn_rule": "feed every receipt verdict back into history; the "
        "next route re-ranks automatically",
        "reputation": scores}


if __name__ == "__main__":
    with open(sys.argv[1]) as fh:
        spec = json.load(fh)
    print(json.dumps(route(spec["intent"], spec["candidates"],
                           spec.get("history"), spec.get("policy")), indent=2))
