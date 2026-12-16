"""Offline checks on the recorded OrbitRouter living loop artifact."""
import json, os

ROOT = os.path.join(os.path.dirname(__file__), "..")
PROOF = json.load(open(os.path.join(ROOT, "docs", "router-loop-proof.json")))
HISTORY = json.load(open(os.path.join(ROOT, "docs", "router-history.json")))


def test_distinct_real_merchants_routed():
    merchants = PROOF["discovered_merchants"]
    assert PROOF["distinct_merchant_count"] == len(merchants) >= 3
    assert len({m["payTo"] for m in merchants}) == len(merchants)
    assert all(m["http_status"] == 402 for m in merchants)
    assert all(m["network"] == "stellar:testnet" for m in merchants)
    assert PROOF["route_before"]["pay_first"] == "sdf-x402-demo"
    rejected = {r["id"] for r in PROOF["route_before"]["rejected"]}
    assert {"rail402-weather", "stellar-fortunes"} <= rejected


def test_payment_bound_and_anchored():
    pay = PROOF["payment"]
    assert pay["http_status_after_payment"] == 200
    assert pay["binding"]["verdict"] == "BOUND"
    assert pay["receipt"]["payment_legs"][0]["classification"]["label"] \
        == "likely_x402"
    assert pay["receipt"]["source_account"] != \
        pay["receipt"]["payment_legs"][0]["from"]  # facilitator settled
    assert pay["anchor_readback"]["tx_hash"] == pay["receipt"]["tx_hash"]


def test_history_saved_and_route_changed():
    d = PROOF["delta"]
    assert d["history_entries_after"] == d["history_entries_before"] + 1
    # History keeps growing after this recorded loop (flip run appends
    # more); the loop entry must remain present, not necessarily last.
    entry = next(e for e in HISTORY["entries"]
                 if e["tx_hash"] == PROOF["history_entry_appended"]["tx_hash"])
    assert entry["verdict"] == "BOUND"
    assert d["sdf_merchant_score_after"] > d["sdf_merchant_score_before"]
    assert d["sdf_route_score_after"] > d["sdf_route_score_before"]
    assert float(d["sdf_expected_cost_after"]) < \
        float(d["sdf_expected_cost_before"])
    assert d["pay_first_after"] == "sdf-x402-demo"


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn(); print("PASS", name)
    print("3/3 PASS")
