import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "verifier"))
from x402_binding import bind, challenge_hash

RECEIPT = {
    "network": "testnet", "tx_hash": "ab" * 32, "verdict": "SETTLED",
    "receipt_sha256": "cd" * 32,
    "payment_legs": [{"from": "GAGENT", "to": "GMERCHANT", "amount": "0.0100000",
                      "asset": "USDC", "asset_issuer": "GISSUER", "type": "soroban_transfer"}],
}
REQ = {"scheme": "exact", "network": "stellar:testnet", "amount": "100000",
       "asset": "USDC", "payTo": "GMERCHANT", "maxTimeoutSeconds": 60,
       "extra": {"areFeesSponsored": True}}
RES = {"url": "https://api.example.com/weather", "description": "weather", "mimeType": "application/json"}

def test_bound_exact():
    b = bind(RECEIPT, REQ, RES)
    assert b["verdict"] == "BOUND" and len(b["binding_sha256"]) == 64, b

def test_amount_off_by_one_atomic_unit_mismatch():
    b = bind(RECEIPT, dict(REQ, amount="100001"), RES)
    assert b["verdict"] == "MISMATCH", b

def test_wrong_payto_mismatch():
    assert bind(RECEIPT, dict(REQ, payTo="GOTHER"), RES)["verdict"] == "MISMATCH"

def test_wrong_network_mismatch():
    assert bind(RECEIPT, dict(REQ, network="stellar:pubnet"), RES)["verdict"] == "MISMATCH"

def test_sac_contract_asset_unverified_not_claimed():
    sac = "C" + "A" * 55
    b = bind(RECEIPT, dict(REQ, asset=sac), RES)
    assert b["verdict"] == "BOUND_ASSET_UNVERIFIED", b
    b2 = bind(RECEIPT, dict(REQ, asset=sac), RES, asset_contract_map={sac: "USDC"})
    assert b2["verdict"] == "BOUND", b2

def test_known_testnet_usdc_sac_bound_with_issuer():
    sac = "CBIELTK6YBZJU5UP2WWQEUCYKLPU6AUNZ2BQ4WWFEIE3USCIHMXQDAMA"
    r = dict(RECEIPT, payment_legs=[dict(RECEIPT["payment_legs"][0],
        asset_issuer="GBBD47IF6LWK7P7MDEVSCWR7DPUWV3NY3DTQEVFL4NAT4AQH3ZLLFLA5")])
    assert bind(r, dict(REQ, asset=sac), RES)["verdict"] == "BOUND"
    bad = dict(RECEIPT, payment_legs=[dict(RECEIPT["payment_legs"][0], asset_issuer="GFAKE")])
    assert bind(bad, dict(REQ, asset=sac), RES)["verdict"] == "MISMATCH"

def test_failed_receipt_not_bound_and_hash_stable():
    r = dict(RECEIPT, verdict="FAILED")
    assert bind(r, REQ, RES)["verdict"] == "MISMATCH"
    assert challenge_hash(REQ) == challenge_hash(dict(reversed(list(REQ.items()))))

if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn(); print("PASS", name)
    print("7/7 PASS")
