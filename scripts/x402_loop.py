#!/usr/bin/env python3
"""Closed x402 loop on Stellar testnet, end to end, no mocks:

1. A local paid endpoint answers GET /weather with HTTP 402 + x402
   PaymentRequired (scheme exact, stellar:testnet, SEP-41 native SAC).
2. The agent client pays exactly the challenged amount via a Soroban
   SEP-41 transfer to payTo, then retries with the tx hash.
3. OrbitReceipt verifies the settlement from Horizon and binds it to the
   captured challenge -> BOUND, then anchors binding_sha256 on Soroban.

Needs stellar-sdk + funded testnet key: STELLAR_SECRET=S... (never printed).
Merchant account is generated fresh and friendbot-funded per run.
Usage: STELLAR_SECRET=S... python3 scripts/x402_loop.py [--amount-xlm 0.01]
Writes docs/x402-loop-proof.json with challenge, tx, receipt, binding, anchor.
"""
import argparse, json, os, sys, threading, time, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "verifier"))
from orbit_receipt import build_receipt, read_anchor
from x402_binding import bind
from stellar_sdk import Asset, Keypair, Network, Server, SorobanServer, TransactionBuilder, scval
from stellar_sdk.soroban_rpc import GetTransactionStatus

ANCHOR = "CCGDKDJXRD2LNRGT2SJ6R7DXZNEMLHOAXTW36QL7DO6IGMLDN32I53UC"
NATIVE_SAC = Asset.native().contract_id(Network.TESTNET_NETWORK_PASSPHRASE)
STATE = {}

class Endpoint(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.headers.get("X-PAYMENT-TX"):
            # merchant verifies on-chain BEFORE serving: settlement must bind
            # BOUND to the exact challenge it issued, else 402 again.
            txh = self.headers["X-PAYMENT-TX"]
            receipt = None
            for _ in range(10):  # Horizon ingestion lag
                try:
                    receipt = build_receipt("testnet", txh); break
                except Exception:
                    time.sleep(2)
            try:
                assert receipt is not None
                verdict = bind(receipt, STATE["challenge"]["accepts"][0],
                               STATE["challenge"]["resource"],
                               asset_contract_map={NATIVE_SAC: "XLM"})["verdict"]
            except Exception:
                verdict = "UNVERIFIABLE"
            if verdict != "BOUND":
                body = json.dumps({"error": "payment does not bind to challenge", "verdict": verdict}).encode()
                self.send_response(402); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
            body = json.dumps({"weather": "rain, 27C, equator", "paid_tx": txh, "verified": "BOUND"}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
        else:
            body = json.dumps(STATE["challenge"]).encode()
            self.send_response(402); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

def friendbot(pub):
    try:
        urllib.request.urlopen(f"https://friendbot.stellar.org?addr={pub}", timeout=30).read()
    except Exception:
        pass  # already funded or friendbot unavailable; payer must be funded

def invoke(server, kp, contract, fn, args):
    src = server.load_account(kp.public_key)
    tx = (TransactionBuilder(src, Network.TESTNET_NETWORK_PASSPHRASE, base_fee=100000)
          .append_invoke_contract_function_op(contract, fn, args).set_timeout(300).build())
    try:
        prepared = server.prepare_transaction(tx)
    except Exception as e:
        raise RuntimeError(f"simulate {fn} failed: {getattr(e,'simulate_transaction_response',e)}") from e
    prepared.sign(kp)
    sent = server.send_transaction(prepared)
    for _ in range(30):
        time.sleep(2); got = server.get_transaction(sent.hash)
        if got.status == GetTransactionStatus.SUCCESS:
            return sent.hash, got.ledger
        if got.status == GetTransactionStatus.FAILED:
            raise RuntimeError(f"invoke {fn} failed: {got.result_xdr}")
    raise TimeoutError(fn)

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--amount-xlm", default="0.01")
    args = ap.parse_args()
    payer = Keypair.from_secret(os.environ["STELLAR_SECRET"])
    merchant = Keypair.random()
    friendbot(payer.public_key)
    # create merchant account (SAC transfer to a brand-new account below the
    # minimum balance fails simulation); classic create_account setup step.
    horizon = Server("https://horizon-testnet.stellar.org")
    src = horizon.load_account(payer.public_key)
    setup = (TransactionBuilder(src, Network.TESTNET_NETWORK_PASSPHRASE, base_fee=100)
             .append_create_account_op(merchant.public_key, "2").set_timeout(300).build())
    setup.sign(payer); horizon.submit_transaction(setup)
    from decimal import Decimal
    atomic = str(int(Decimal(args.amount_xlm) * 10_000_000))
    STATE["challenge"] = {
        "x402Version": 2,
        "resource": {"url": "http://127.0.0.1/weather", "description": "OrbitReceipt demo paid weather endpoint (self-hosted for this proof)",
                     "mimeType": "application/json"},
        "accepts": [{"scheme": "exact", "network": "stellar:testnet", "amount": atomic,
                     "asset": NATIVE_SAC, "payTo": merchant.public_key,
                     "maxTimeoutSeconds": 60, "extra": {"areFeesSponsored": False}}],
    }
    srv = HTTPServer(("127.0.0.1", 0), Endpoint)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}/weather"
    try:
        urllib.request.urlopen(url, timeout=10)
        raise RuntimeError("expected HTTP 402")
    except urllib.error.HTTPError as e:
        assert e.code == 402, e.code
        challenge = json.loads(e.read())
    req = challenge["accepts"][0]
    server = SorobanServer("https://soroban-testnet.stellar.org")
    tx_hash, ledger = invoke(server, payer, NATIVE_SAC, "transfer", [
        scval.to_address(payer.public_key), scval.to_address(req["payTo"]),
        scval.to_int128(int(req["amount"]))])
    paid = urllib.request.Request(url, headers={"X-PAYMENT-TX": tx_hash})
    resource = json.loads(urllib.request.urlopen(paid, timeout=10).read())
    srv.shutdown()
    for _ in range(15):  # Horizon ingestion lag
        try:
            receipt = build_receipt("testnet", tx_hash); break
        except urllib.error.HTTPError:
            time.sleep(2)
    binding = bind(receipt, req, challenge["resource"],
                   asset_contract_map={NATIVE_SAC: "XLM"})
    anchor_tx, anchor_ledger = invoke(server, payer, ANCHOR, "anchor", [
        scval.to_address(payer.public_key),
        scval.to_bytes(bytes.fromhex(binding["binding_sha256"])),
        scval.to_bytes(bytes.fromhex(tx_hash)), scval.to_uint32(0),
        scval.to_uint32(receipt["ledger"])])
    proof = {"loop": "402 challenge -> SEP-41 payment -> resource -> OrbitReceipt BOUND -> Soroban anchor",
             "challenge": challenge, "payment_tx": tx_hash, "payment_ledger": ledger,
             "resource_response": resource, "receipt": receipt, "binding": binding,
             "anchor_tx": anchor_tx, "anchor_ledger": anchor_ledger,
             "anchor_readback": read_anchor("testnet", binding["binding_sha256"])}
    out = os.path.join(os.path.dirname(__file__), "..", "docs", "x402-loop-proof.json")
    with open(out, "w") as f: json.dump(proof, f, indent=2)
    print(json.dumps({"binding_verdict": binding["verdict"], "payment_tx": tx_hash,
                      "anchor_tx": anchor_tx, "binding_sha256": binding["binding_sha256"],
                      "proof": "docs/x402-loop-proof.json"}, indent=2))
    return 0 if binding["verdict"] == "BOUND" else 1

if __name__ == "__main__":
    sys.exit(main())
