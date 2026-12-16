import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "verifier"))
from orbit_receipt import payment_legs

def test_soroban_transfer_leg():
    ops = [{"type": "invoke_host_function", "source_account": "GAAA",
            "asset_balance_changes": [{"type": "transfer", "from": "CAAA", "to": "GBBB",
                                       "amount": "10.0000000", "asset_type": "native"}]}]
    legs = payment_legs(ops)
    assert legs[0]["from"] == "CAAA" and legs[0]["amount"] == "10.0000000" and legs[0]["asset"] == "XLM"

def test_classic_payment_leg():
    ops = [{"type": "payment", "from": "GAAA", "to": "GBBB", "amount": "0.0100000", "asset_code": "USDC", "asset_issuer": "GISS"}]
    legs = payment_legs(ops)
    assert legs[0]["asset"] == "USDC" and legs[0]["to"] == "GBBB"

def test_no_transfer_invocation():
    ops = [{"type": "invoke_host_function", "source_account": "GAAA", "asset_balance_changes": []}]
    legs = payment_legs(ops)
    assert legs[0]["amount"] is None

if __name__ == "__main__":
    test_soroban_transfer_leg(); test_classic_payment_leg(); test_no_transfer_invocation()
    print("3/3 PASS")
