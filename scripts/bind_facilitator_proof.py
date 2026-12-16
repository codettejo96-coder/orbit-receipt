#!/usr/bin/env python3
"""Bind the third-party facilitator settlement to its captured 402 challenge
and anchor the binding hash on Soroban.

Input: docs/facilitator-proof-raw.json (from examples/facilitator-proof/pay.mjs)
Output: docs/facilitator-proof.json — challenge, settle response, receipt
(likely_x402: facilitator is tx source, payer signed only the auth entry),
binding verdict BOUND, anchor tx + read-back.

Needs stellar-sdk + STELLAR_SECRET (testnet anchor reporter; never printed).
"""
import json, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "verifier"))
from orbit_receipt import build_receipt, read_anchor
from x402_binding import bind
from stellar_sdk import Keypair, Network, SorobanServer, TransactionBuilder, scval
from stellar_sdk.soroban_rpc import GetTransactionStatus

ANCHOR = "CCGDKDJXRD2LNRGT2SJ6R7DXZNEMLHOAXTW36QL7DO6IGMLDN32I53UC"
ROOT = os.path.join(os.path.dirname(__file__), "..")

def main():
    with open(os.path.join(ROOT, "docs/facilitator-proof-raw.json")) as f:
        raw = json.load(f)
    tx_hash = raw["settle"]["transaction"]
    receipt = build_receipt("testnet", tx_hash)
    req = raw["challenge"]["accepts"][0]
    binding = bind(receipt, req, raw["challenge"].get("resource"))
    assert binding["verdict"] == "BOUND", binding
    # Idempotent: if this binding is already anchored, do not anchor twice
    # (contract rejects duplicates); reuse the existing anchor record.
    existing = None
    for _ in range(3):
        try:
            existing = read_anchor("testnet", binding["binding_sha256"]); break
        except Exception:
            time.sleep(2)
    if existing:
        proof = {
            "proof": "third-party merchant + third-party facilitator settlement, bound BOUND",
            "merchant_endpoint": raw["url"], "challenge": raw["challenge"],
            "http_status_after_payment": raw["http_status"],
            "settle_response": raw["settle"], "receipt": receipt, "binding": binding,
            "anchor_tx": os.environ.get("ANCHOR_TX"),
            "anchor_ledger": existing.get("last_modified_ledger"),
            "anchor_readback": existing,
            "honest_scope": "Merchant is SDF's public x402 demo endpoint and settlement was "
                            "submitted/sponsored by its facilitator (tx source != payer). "
                            "We only signed the auth entry and verified + anchored the result.",
        }
        with open(os.path.join(ROOT, "docs/facilitator-proof.json"), "w") as f:
            json.dump(proof, f, indent=2)
        print(json.dumps({"verdict": binding["verdict"], "already_anchored": True,
                          "tx": tx_hash, "anchor_ledger": proof["anchor_ledger"],
                          "binding_sha256": binding["binding_sha256"]}, indent=2))
        return
    payer = Keypair.from_secret(os.environ["STELLAR_SECRET"])
    server = SorobanServer("https://soroban-testnet.stellar.org")
    src = server.load_account(payer.public_key)
    tx = (TransactionBuilder(src, Network.TESTNET_NETWORK_PASSPHRASE, base_fee=100000)
          .append_invoke_contract_function_op(ANCHOR, "anchor", [
              scval.to_address(payer.public_key),
              scval.to_bytes(bytes.fromhex(binding["binding_sha256"])),
              scval.to_bytes(bytes.fromhex(tx_hash)),
              scval.to_uint32(0), scval.to_uint32(receipt["ledger"])])
          .set_timeout(300).build())
    prepared = server.prepare_transaction(tx)
    prepared.sign(payer)
    sent = server.send_transaction(prepared)
    anchor_ledger = None
    for _ in range(30):
        time.sleep(2)
        got = server.get_transaction(sent.hash)
        if got.status == GetTransactionStatus.SUCCESS:
            anchor_ledger = got.ledger; break
        if got.status == GetTransactionStatus.FAILED:
            raise RuntimeError(f"anchor failed: {got.result_xdr}")
    proof = {
        "proof": "third-party merchant + third-party facilitator settlement, bound BOUND",
        "merchant_endpoint": raw["url"],
        "challenge": raw["challenge"],
        "http_status_after_payment": raw["http_status"],
        "settle_response": raw["settle"],
        "receipt": receipt,
        "binding": binding,
        "anchor_tx": sent.hash,
        "anchor_ledger": anchor_ledger,
         "anchor_readback": next((read_anchor("testnet", binding["binding_sha256"])
                                  for _ in range(1)), None),
        "honest_scope": "Merchant is SDF's public x402 demo endpoint and settlement was "
                        "submitted/sponsored by its facilitator (tx source != payer). "
                        "We only signed the auth entry and verified + anchored the result.",
    }
    out = os.path.join(ROOT, "docs/facilitator-proof.json")
    with open(out, "w") as f:
        json.dump(proof, f, indent=2)
    print(json.dumps({"verdict": binding["verdict"],
                      "classification": receipt["payment_legs"][0]["classification"],
                      "tx": tx_hash, "anchor_tx": sent.hash,
                      "binding_sha256": binding["binding_sha256"]}, indent=2))

if __name__ == "__main__":
    main()
