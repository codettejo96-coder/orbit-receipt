#!/usr/bin/env python3
"""OrbitRouter living loop, recorded end to end on Stellar testnet.

One recorded iteration of the renovated agent loop:

  discover distinct real merchants (live 402 challenges, median latency)
  -> route (intent + persistent receipt history)
  -> pay the routed merchant (SDF public x402 demo; its third-party
     facilitator settles, tx source != payer)
  -> bind settlement to challenge: BOUND, anchored on Soroban
  -> append the BOUND receipt to docs/router-history.json (persistent)
  -> route again with the same candidates/latency: the route changes
     because the merchant earned reputation from a verified receipt.

Candidates are four distinct real merchants probed live at runtime:
SDF demo, Stellar-Policy-Pay demo, Rail402 weather demo, Stellar
Fortunes. Intent is a protected-content / checkout-data API call, so
weather and fortune are rejected on tag fit (tepat sasaran) even though
weather is cheaper: it is not a substitute for what the agent needs.

History is seeded once from docs/facilitator-proof.json (the first real
BOUND receipt this payer earned) and then grows by one entry per loop
run. Re-running pays another 0.01 testnet USDC and appends again.

Needs: node + examples/facilitator-proof deps, stellar-sdk, and the
testnet payer identity (STELLAR_SECRET env, or STELLAR_IDENTITY_TOML
pointing at a stellar-cli identity file; the secret is never printed).
Output: docs/router-loop-proof.json + docs/router-history.json.
"""
import base64, json, os, statistics, subprocess, sys, time
import urllib.error, urllib.request
from datetime import datetime, timezone

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "verifier"))
from orbit_receipt import build_receipt, read_anchor  # noqa: E402
from router import route  # noqa: E402
from x402_binding import bind  # noqa: E402

ANCHOR = "CCGDKDJXRD2LNRGT2SJ6R7DXZNEMLHOAXTW36QL7DO6IGMLDN32I53UC"
SDF_FACILITATOR = "GB7FDKSNH3KPFPP2WKDNYWCLKNZP5V6RJUDXVJIEC4WGCDRWFJWLVOM7"
MERCHANTS = [
    {"id": "sdf-x402-demo",
     "url": "https://stellar.org/x402-demo/api/protected/testnet",
     "tags": ["protected-content", "api"], "facilitator": SDF_FACILITATOR,
     "facilitator_source": "tx source of prior facilitator-proof settlement"},
    {"id": "policy-pay-demo",
     "url": "https://stellar-policy-pay.vercel.app/api/demo/x402/data",
     "tags": ["checkout-data", "api"], "facilitator": None,
     "facilitator_source": "unknown until a settlement is observed"},
    {"id": "rail402-weather",
     "url": "https://demo.rail402.dev/weather?city=Jakarta",
     "tags": ["weather", "api"], "facilitator": None,
     "facilitator_source": "unknown until a settlement is observed"},
    {"id": "stellar-fortunes",
     "url": "https://try-cli-jukj.onrender.com/fortune",
     "tags": ["fortune", "fun", "api"], "facilitator": None,
     "facilitator_source": "unknown until a settlement is observed"},
]
INTENT = {"need": "x402 protected-content / checkout-data API call",
          "tags": ["protected-content", "checkout-data"], "budget": "0.05"}
POLICY = {"caps": {"USDC": "0.05"}}
HISTORY_PATH = os.path.join(ROOT, "docs", "router-history.json")
PROOF_PATH = os.path.join(ROOT, "docs", "router-loop-proof.json")
RAW_PATH = os.path.join(ROOT, "docs", "router-loop-raw.json")


def probe(url, tries=3):
    """Live 402 challenge + median latency. Returns (challenge, ms, status)."""
    lat, challenge, status = [], None, None
    for _ in range(tries):
        t0 = time.time()
        req = urllib.request.Request(url, headers={
            "User-Agent": "OrbitRouter-loop/1.0", "Accept": "application/json"})
        headers = {}
        try:
            with urllib.request.urlopen(req, timeout=45) as r:
                status, headers = r.status, dict(r.headers)
        except urllib.error.HTTPError as e:
            status, headers = e.code, dict(e.headers)
        except Exception:  # transient disconnect/timeout: retry, then skip
            status = None
            time.sleep(1)
        lat.append(int((time.time() - t0) * 1000))
        pr = headers.get("payment-required") or headers.get("Payment-Required")
        if pr:
            challenge = json.loads(base64.b64decode(pr))
    return challenge, int(statistics.median(lat)), status


def load_history():
    if os.path.exists(HISTORY_PATH):
        with open(HISTORY_PATH) as f:
            return json.load(f)
    with open(os.path.join(ROOT, "docs", "facilitator-proof.json")) as f:
        prior = json.load(f)
    leg = prior["receipt"]["payment_legs"][0]
    return {"product": "OrbitRouter receipt history",
            "note": "Persistent reputation input. Seeded from the first real "
                    "BOUND facilitator receipt; one entry appended per "
                    "recorded router loop run.",
            "entries": [{
                "merchant": leg["to"],
                "facilitator": prior["receipt"]["source_account"],
                "verdict": prior["binding"]["verdict"],
                "tx_hash": prior["receipt"]["tx_hash"],
                "ledger": prior["receipt"]["ledger"],
                "amount": leg["amount"], "asset": leg["asset"],
                "resource": prior["merchant_endpoint"],
                "recorded_at": prior["receipt"]["created_at"],
                "source": "docs/facilitator-proof.json (seed)"}]}


def payer_keypair():
    from stellar_sdk import Keypair
    if os.environ.get("STELLAR_SECRET"):
        return Keypair.from_secret(os.environ["STELLAR_SECRET"])
    toml = os.environ.get("STELLAR_IDENTITY_TOML")
    if not toml:
        raise SystemExit("set STELLAR_SECRET or STELLAR_IDENTITY_TOML "
                         "(testnet payer; never printed)")
    with open(toml) as f:
        for line in f:
            if line.strip().startswith("seed_phrase"):
                phrase = line.split("=", 1)[1].strip().strip('"')
                return Keypair.from_mnemonic_phrase(phrase)
    raise SystemExit("no seed_phrase in identity toml")


def anchor_binding(keypair, binding, receipt):
    from stellar_sdk import Network, SorobanServer, TransactionBuilder, scval
    from stellar_sdk.soroban_rpc import GetTransactionStatus
    existing = None
    for _ in range(3):
        try:
            existing = read_anchor("testnet", binding["binding_sha256"])
            break
        except Exception:
            time.sleep(2)
    if existing:
        return {"anchor_tx": None, "already_anchored": True,
                "anchor_readback": existing}
    server = SorobanServer("https://soroban-testnet.stellar.org")
    src = server.load_account(keypair.public_key)
    tx = (TransactionBuilder(src, Network.TESTNET_NETWORK_PASSPHRASE,
                             base_fee=100000)
          .append_invoke_contract_function_op(ANCHOR, "anchor", [
              scval.to_address(keypair.public_key),
              scval.to_bytes(bytes.fromhex(binding["binding_sha256"])),
              scval.to_bytes(bytes.fromhex(receipt["tx_hash"])),
              scval.to_uint32(0), scval.to_uint32(receipt["ledger"])])
          .set_timeout(300).build())
    prepared = server.prepare_transaction(tx)
    prepared.sign(keypair)
    sent = server.send_transaction(prepared)
    ledger = None
    for _ in range(30):
        time.sleep(2)
        got = server.get_transaction(sent.hash)
        if got.status == GetTransactionStatus.SUCCESS:
            ledger = got.ledger
            break
        if got.status == GetTransactionStatus.FAILED:
            raise RuntimeError(f"anchor failed: {got.result_xdr}")
    # Readback can hit transient RPC disconnects after the anchor tx has
    # already landed; retry, and never lose the payment proof over it.
    readback, readback_error = None, None
    for _ in range(5):
        try:
            readback = read_anchor("testnet", binding["binding_sha256"])
            if readback:
                break
        except Exception as e:  # noqa: BLE001 - recorded, not hidden
            readback_error = str(e)
        time.sleep(2)
    return {"anchor_tx": sent.hash, "anchor_ledger": ledger,
            "already_anchored": False, "anchor_readback": readback,
            "anchor_readback_error": readback_error}


def main():
    candidates, discovered = [], []
    for m in MERCHANTS:
        challenge, ms, status = probe(m["url"])
        assert status == 402 and challenge, (m["id"], status)
        req = challenge["accepts"][0]
        candidates.append({"id": m["id"], "challenge": challenge,
                           "tags": m["tags"], "facilitator": m["facilitator"],
                           "latency_ms": ms})
        discovered.append({"id": m["id"], "url": m["url"], "http_status": status,
                           "median_latency_ms": ms, "payTo": req["payTo"],
                           "amount_atomic": req["amount"],
                           "network": req["network"], "tags": m["tags"],
                           "description": (challenge.get("resource") or {})
                           .get("description"),
                           "facilitator": m["facilitator"],
                           "facilitator_source": m["facilitator_source"]})
        print(f"discovered {m['id']}: 402 payTo={req['payTo'][:8]}… "
              f"amount={req['amount']} latency_median={ms}ms")
    merchants = {d["payTo"] for d in discovered}
    assert len(merchants) == len(discovered), "merchants must be distinct"

    history = load_history()
    hist_before = list(history["entries"])
    route1 = route(INTENT, candidates, hist_before, POLICY)
    print("route1 pay_first:", route1["pay_first"],
          "ranking:", [(r["id"], r["route_score"]) for r in route1["ranking"]],
          "rejected:", [r["id"] for r in route1["rejected"]])
    assert route1["pay_first"] == "sdf-x402-demo", route1

    keypair = payer_keypair()
    env = dict(os.environ, STELLAR_SECRET=keypair.secret)
    pay = subprocess.run(
        ["node", "pay.mjs", MERCHANTS[0]["url"], RAW_PATH],
        cwd=os.path.join(ROOT, "examples", "facilitator-proof"),
        env=env, capture_output=True, text=True, timeout=180)
    print(pay.stdout.strip())
    if pay.returncode:
        raise SystemExit(f"pay failed: {pay.stderr[-800:]}")
    with open(RAW_PATH) as f:
        raw = json.load(f)
    tx_hash = raw["settle"]["transaction"]
    receipt = build_receipt("testnet", tx_hash)
    binding = bind(receipt, raw["challenge"]["accepts"][0],
                   raw["challenge"].get("resource"))
    assert binding["verdict"] == "BOUND", binding
    leg = receipt["payment_legs"][0]
    print(f"paid tx={tx_hash} ledger={receipt['ledger']} "
          f"verdict={binding['verdict']} class={leg['classification']['label']}")
    anchor = anchor_binding(keypair, binding, receipt)
    print("anchor:", anchor.get("anchor_tx"), anchor.get("anchor_ledger"))

    entry = {"merchant": leg["to"], "facilitator": receipt["source_account"],
             "verdict": binding["verdict"], "tx_hash": tx_hash,
             "ledger": receipt["ledger"], "amount": leg["amount"],
             "asset": leg["asset"], "resource": raw["url"],
             "recorded_at": datetime.now(timezone.utc)
             .strftime("%Y-%m-%dT%H:%M:%SZ"),
             "source": "scripts/router_loop.py recorded run"}
    history["entries"] = hist_before + [entry]
    with open(HISTORY_PATH, "w") as f:
        json.dump(history, f, indent=2)

    route2 = route(INTENT, candidates, history["entries"], POLICY)
    print("route2 pay_first:", route2["pay_first"],
          "ranking:", [(r["id"], r["route_score"]) for r in route2["ranking"]])
    r1 = next(r for r in route1["ranking"] if r["id"] == "sdf-x402-demo")
    r2 = next(r for r in route2["ranking"] if r["id"] == "sdf-x402-demo")
    delta = {
        "pay_first_before": route1["pay_first"],
        "pay_first_after": route2["pay_first"],
        "sdf_route_score_before": r1["route_score"],
        "sdf_route_score_after": r2["route_score"],
        "sdf_expected_cost_before": r1["expected_cost"],
        "sdf_expected_cost_after": r2["expected_cost"],
        "sdf_success_prob_before": r1["success_prob"],
        "sdf_success_prob_after": r2["success_prob"],
        "sdf_merchant_score_before": r1["merchant_score"],
        "sdf_merchant_score_after": r2["merchant_score"],
        "sdf_merchant_tier_before": r1["merchant_tier"],
        "sdf_merchant_tier_after": r2["merchant_tier"],
        "history_entries_before": len(hist_before),
        "history_entries_after": len(history["entries"]),
        "ranking_before": [r["id"] for r in route1["ranking"]],
        "ranking_after": [r["id"] for r in route2["ranking"]],
        "rejected": [r["id"] for r in route1["rejected"]],
    }
    proof = {
        "proof": "OrbitRouter living loop: distinct real merchants probed "
                 "live, route, pay SDF demo via its third-party "
                 "facilitator, BOUND, history appended, route changes",
        "recorded_at": entry["recorded_at"],
        "intent": INTENT, "policy": POLICY,
        "discovered_merchants": discovered,
        "distinct_merchant_count": len(merchants),
        "route_before": route1,
        "payment": {"url": raw["url"], "challenge": raw["challenge"],
                    "http_status_after_payment": raw["http_status"],
                    "settle_response": raw["settle"], "receipt": receipt,
                    "binding": binding, **anchor},
        "history_before": hist_before,
        "history_entry_appended": entry,
        "history_after": history["entries"],
        "route_after": route2,
        "delta": delta,
        "honest_scope": "Merchants are distinct real third-party endpoints "
                        "probed live (402 challenges captured at runtime, "
                        "median latency of 3 probes). Weather is cheaper "
                        "but rejected on tag fit: not a substitute for a "
                        "protected-content/checkout-data call. Payment leg "
                        "is SDF's public demo; its facilitator settled "
                        "(tx source != payer). Route-after reuses the same "
                        "candidates and latency so the only changed input "
                        "is the appended BOUND receipt in persistent "
                        "history. Testnet USDC, no mainnet funds.",
    }
    with open(PROOF_PATH, "w") as f:
        json.dump(proof, f, indent=2)
    print(json.dumps(delta, indent=2))
    print("wrote docs/router-loop-proof.json + docs/router-history.json")


if __name__ == "__main__":
    main()
