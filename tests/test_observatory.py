import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "verifier"))
from observatory import summarize

OPS = [
    {"type": "payment", "from": "GAGENT1", "to": "GMERCH", "amount": "0.0100000",
     "asset_code": "USDC", "asset_issuer": "GISS", "transaction_hash": "aaa",
     "transaction_successful": True, "created_at": "2026-12-17T00:00:00Z"},
    {"type": "payment", "from": "GAGENT2", "to": "GMERCH", "amount": "0.0200000",
     "asset_code": "USDC", "asset_issuer": "GISS", "transaction_hash": "bbb",
     "transaction_successful": True, "created_at": "2026-12-17T00:01:00Z"},
    {"type": "invoke_host_function", "source_account": "GAGENT1",
     "asset_balance_changes": [{"type": "transfer", "from": "CAAA", "to": "GBBB",
                                "amount": "10.0000000", "asset_type": "native"}],
     "transaction_hash": "ccc", "transaction_successful": False,
     "created_at": "2026-12-17T00:02:00Z"},
    {"type": "create_account", "source_account": "GX", "transaction_hash": "ddd",
     "transaction_successful": True},
]

def test_summarize():
    s = summarize(OPS)
    assert s["payment_legs"] == 3 and s["settled_legs"] == 2 and s["failed_legs"] == 1
    assert s["top_recipients"][0]["account"] == "GMERCH"
    assert s["top_recipients"][0]["payments"] == 2
    from decimal import Decimal; assert Decimal(s["volume_by_asset"]["USDC"]) == Decimal("0.03")
    assert s["recent_failures"][0]["tx_hash"] == "ccc"

if __name__ == "__main__":
    test_summarize(); print("observatory 1/1 PASS")
