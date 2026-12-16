import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "verifier"))
from orbit_receipt import payment_legs, classify_leg, parse_caps, anchor_ledger_key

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

def test_classify_x402():
    leg = {"type": "soroban_transfer", "from": "GA", "to": "GM", "amount": "0.0100000", "asset": "USDC"}
    assert classify_leg(leg, "GFACIL", 1)["label"] == "likely_x402"
    noise = {"type": "payment", "from": "GA", "to": "GB", "amount": "500", "asset": "XLM"}
    assert classify_leg(noise, "GA", 1)["label"] == "other"

def test_asset_caps():
    assert parse_caps(None, ["USDC:1", "XLM:5"]) == {"USDC": 1.0, "XLM": 5.0}
    assert parse_caps(5, ["USDC:1"]) == {"*": 5, "USDC": 1.0}

def test_anchor_key():
    assert anchor_ledger_key(
        "CCGDKDJXRD2LNRGT2SJ6R7DXZNEMLHOAXTW36QL7DO6IGMLDN32I53UC",
        "6aa58ac4e81b3d9a0f51ad63941d97362d4978ddb75285551e69cd8894c1a867") == \
        "AAAABgAAAAGMNQ03iPS2xNPUk+j8d8tIxZ3AvO2/QX8bvIMxY270jgAAABAAAAABAAAAAgAAAA8AAAAGQW5jaG9yAAAAAAANAAAAIGqlisToGz2aD1GtY5QdlzYtSXjdt1KFVR5pzYiUwahnAAAAAQ=="

if __name__ == "__main__":
    test_soroban_transfer_leg(); test_classic_payment_leg(); test_no_transfer_invocation()
    test_classify_x402(); test_asset_caps(); test_anchor_key()
    print("6/6 PASS")
