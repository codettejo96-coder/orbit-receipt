import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "verifier"))
from router import route, reputation

ROOT = os.path.join(os.path.dirname(__file__), "..")
SPEC = json.load(open(os.path.join(ROOT, "docs/route-example.json")))

def test_routes_cheapest_reliable_not_first_listed():
    r = route(SPEC["intent"], SPEC["candidates"], SPEC["history"], SPEC["policy"])
    assert r["verdict"] == "PAY" and r["pay_first"] == "sdf-x402-demo", r
    assert r["saving"]["vs_blind_first_pay_pct"] > 50, r["saving"]
    assert r["plan"]["max_attempts_in_budget"] == 5
    assert len(r["plan"]["idempotency_key"]) == 32
    assert [x["id"] for x in r["rejected"]] == ["over-cap"], r["rejected"]

def test_reputation_rewards_bound_demotes_failed():
    s = reputation([{"merchant": "GA", "verdict": "BOUND"}] * 4
                   + [{"merchant": "GB", "verdict": "FAILED"}] * 2)
    assert s["GA"]["tier"] == "ORBIT_SILVER" and s["GA"]["success_prob"] > 0.7
    assert s["GB"]["score"] < 0 and s["GB"]["success_prob"] < 0.4

def test_learning_loop_reroutes_after_failure():
    cands = json.loads(json.dumps(SPEC["candidates"][:2]))
    cands[0]["challenge"]["accepts"][0]["amount"] = "100000"  # equal price
    cands[0]["tags"] = ["api", "data"]
    cands[0]["challenge"]["accepts"][0]["extra"]["areFeesSponsored"] = True
    cands[0]["challenge"]["accepts"][0]["payTo"] = "GOTHER"
    before = route(SPEC["intent"], cands, SPEC["history"], SPEC["policy"])
    assert before["pay_first"] == "sdf-x402-demo", before  # proven BOUND wins
    hist = SPEC["history"] + [{"merchant":
        "GCHEI4PQEFJOA27MNZRPQNLGURS6KASW76X5UZCUZIXCOJLKXYCXOR2W",
        "verdict": "POLICY_BREACH"}] * 3
    after = route(SPEC["intent"], cands, hist, SPEC["policy"])
    assert after["pay_first"] == "expensive-first-listed", after  # demoted

def test_no_route_when_all_rejected():
    r = route(SPEC["intent"], SPEC["candidates"][2:], [], SPEC["policy"])
    assert r["verdict"] == "NO_ROUTE", r

if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn(); print("PASS", name)
    print("4/4 PASS")
