"""Offline checks on the recorded OrbitRouter decision-flip artifact."""
import json, os

ROOT = os.path.join(os.path.dirname(__file__), "..")
PROOF = json.load(open(os.path.join(ROOT, "docs", "router-flip-proof.json")))
HISTORY = json.load(open(os.path.join(ROOT, "docs", "router-history.json")))
SCRIPT = open(os.path.join(ROOT, "scripts", "router_flip.py")).read()


def test_no_winner_asserted_generic_executor():
    # The executor must follow route() output, never a named winner.
    assert 'assert route' not in SCRIPT and 'pay_first"] ==' not in SCRIPT
    assert 'by_id[winner]' in SCRIPT and 'by_id[fallback]' in SCRIPT


def test_decision_actually_flipped_live():
    d = PROOF["delta"]
    assert d["flipped"] is True
    assert d["pay_first_before"] != d["pay_first_after_exploration"]
    assert d["execution_merchant"] == d["pay_first_after_exploration"]
    assert d["execution_merchant"] != d["pay_first_before"]
    # Ranking order itself changed, not just scores.
    assert d["ranking_before"][0]["id"] == d["pay_first_before"]
    assert d["ranking_after_exploration"][0]["id"] == \
        d["pay_first_after_exploration"]


def test_second_substitute_paid_bound_anchored():
    steps = PROOF["steps"]
    explore = [s for s in steps if s["kind"] == "exploration"]
    execute = [s for s in steps if s["kind"] == "execution"]
    assert explore and len(execute) == 1
    assert all(s["merchant_id"] == PROOF["delta"]["execution_merchant"]
               for s in explore + execute)
    for pay in PROOF["payments"]:
        assert pay["http_status"] == 200
        assert pay["binding"]["verdict"] == "BOUND"
        assert pay["receipt"]["source_account"] != \
            pay["receipt"]["payment_legs"][0]["from"]  # facilitator settled
        assert pay["anchor_readback"]["tx_hash"] == \
            pay["receipt"]["tx_hash"]


def test_demotion_and_history_persisted():
    # The substitute that failed settlement live stays demoted in history
    # and in every ranking of the recorded run.
    failed = [e for e in HISTORY["entries"] if e["verdict"] == "FAILED"]
    assert failed and failed[0]["http_status"] == 503
    d = PROOF["delta"]
    assert d["history_entries_after"] == \
        d["history_entries_before"] + len(PROOF["payments"])
    hist_txs = {e["tx_hash"] for e in HISTORY["entries"]}
    assert all(s["tx_hash"] in hist_txs for s in PROOF["steps"])
    demoted = [r for r in d["ranking_final"]
               if r["merchant_tier"] == "DEMOTED"]
    assert demoted and demoted[0]["merchant_score"] < 0


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn(); print("PASS", name)
    print("4/4 PASS")
