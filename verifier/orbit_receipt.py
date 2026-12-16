#!/usr/bin/env python3
"""OrbitReceipt verifier: turn a Stellar tx hash into a human receipt.

Fetches a transaction + its operations from Horizon (testnet or mainnet),
extracts payment legs, applies simple policy checks (cap, allowlist),
and emits a canonical JSON receipt whose SHA-256 can be anchored in the
Soroban receipt-anchor contract. No keys, no custody, read-only.
"""
import argparse, base64, binascii, hashlib, json, struct, sys, urllib.request, urllib.error
from decimal import Decimal, InvalidOperation

HORIZON = {
    "testnet": "https://horizon-testnet.stellar.org",
    "mainnet": "https://horizon.stellar.org",
}

def fetch(url):
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "orbit-receipt/0.1"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)

def payment_legs(ops):
    legs = []
    for op in ops:
        t = op.get("type")
        if t in ("payment", "path_payment_strict_receive", "path_payment_strict_send"):
            legs.append({
                "from": op.get("from") or op.get("source_account"),
                "to": op.get("to"),
                "amount": op.get("amount"),
                "asset": op.get("asset_code") or "XLM",
                "asset_issuer": op.get("asset_issuer"),
                "type": t,
            })
        elif t == "invoke_host_function":
            changes = [c for c in (op.get("asset_balance_changes") or []) if c.get("type") == "transfer"]
            if changes:
                for c in changes:
                    legs.append({
                        "from": c.get("from"),
                        "to": c.get("to"),
                        "amount": c.get("amount"),
                        "asset": c.get("asset_code") or "XLM",
                        "asset_issuer": c.get("asset_issuer"),
                        "type": "soroban_transfer",
                    })
            else:
                legs.append({
                    "from": op.get("source_account"),
                    "to": None,
                    "amount": None,
                    "asset": None,
                    "asset_issuer": None,
                    "type": t,
                    "note": "Soroban invocation with no token transfer",
                })
    return legs

STABLECOINS = {"USDC", "EURC", "PYUSD", "USDP"}
ANCHOR_CONTRACT = "CCGDKDJXRD2LNRGT2SJ6R7DXZNEMLHOAXTW36QL7DO6IGMLDN32I53UC"
SOROBAN_RPC = {"testnet": "https://soroban-testnet.stellar.org",
               "mainnet": "https://mainnet.sorobanrpc.com"}

def classify_leg(leg, op_source=None, legs_in_tx=1):
    """Heuristic x402/agent signal. x402 exact on Stellar = one SEP-41
    transfer(from,to,amount) auth entry; facilitator is tx source and pays
    the fee, so source != payer. Honest label, never proof."""
    score, reasons = 0, []
    amt = Decimal(str(leg["amount"])) if leg.get("amount") is not None else None
    if leg.get("type") == "soroban_transfer":
        score += 2; reasons.append("SEP-41 Soroban transfer")
        if legs_in_tx == 1:
            score += 2; reasons.append("single transfer leg (x402 exact shape)")
        if op_source and leg.get("from") and op_source != leg["from"]:
            score += 3; reasons.append("facilitator-sponsored: tx source != payer")
    if leg.get("asset") in STABLECOINS:
        score += 2; reasons.append(f"stablecoin {leg['asset']}")
        if amt is not None and 0 < amt <= 1:
            score += 2; reasons.append("micropayment <= 1 stablecoin")
    elif leg.get("asset") == "XLM" and amt is not None and 0 < amt <= 5:
        score += 1; reasons.append("small XLM payment")
    label = "likely_x402" if score >= 9 else "possible_agent" if score >= 4 else "other"
    return {"label": label, "score": score, "reasons": reasons}

def parse_caps(cap=None, cap_specs=None):
    """--cap N = legacy all-asset cap; --cap-asset USDC:1 repeatable."""
    caps = {}
    if cap is not None:
        caps["*"] = Decimal(str(cap))
    for spec in cap_specs or []:
        asset, _, amount = spec.partition(":")
        if not asset or not amount:
            raise ValueError(f"bad --cap-asset {spec!r}, want ASSET:AMOUNT")
        caps[asset.upper()] = Decimal(amount)
    return caps or None

def cap_str(d):
    """Canonical cap string, byte-stable with legacy receipts: Decimal
    internally (no float money), rendered like the old float str()."""
    d = Decimal(str(d)).normalize()
    if d == d.to_integral_value():
        return f"{d:.1f}"
    if abs(d) < Decimal("0.0001"):
        mant, _, exp = format(d, "e").partition("e")
        return f"{mant}e-{abs(int(exp)):02d}"
    return format(d, "f")

def _xdr_u32(n): return struct.pack(">I", n)
def _xdr_bytes(b):
    pad = (4 - len(b) % 4) % 4
    return _xdr_u32(len(b)) + b + b"\0" * pad
def _strkey_decode(s):
    raw = base64.b32decode(s)
    return raw[1:-2]  # version byte + payload + crc16

def anchor_ledger_key(contract, receipt_hash_hex):
    """LedgerKey XDR (base64) for DataKey::Anchor(receipt_hash), zero-dep."""
    key = (_xdr_u32(16) + _xdr_u32(1) + _xdr_u32(2)          # ScVal vec, 2 items
           + _xdr_u32(15) + _xdr_bytes(b"Anchor")             # symbol
           + _xdr_u32(13) + _xdr_bytes(bytes.fromhex(receipt_hash_hex)))
    lk = (_xdr_u32(6)                                          # CONTRACT_DATA
          + _xdr_u32(1) + _strkey_decode(contract)             # ScAddress contract
          + key + _xdr_u32(1))                                 # persistent
    return base64.b64encode(lk).decode()

def _read_u32(b, o): return struct.unpack(">I", b[o:o+4])[0], o + 4
def _read_xdr_bytes(b, o):
    n, o = _read_u32(b, o)
    return b[o:o+n], o + n + ((4 - n % 4) % 4)

def parse_anchor_value(xdr_b64):
    """Decode LedgerEntry -> Anchor struct fields (ScMap)."""
    b = base64.b64decode(xdr_b64)
    # skip: type(6) lastModified, ext, contract addr, key vec, durability
    o = 4 + 4 + 4 + 32  # lastModified, data type, ScAddress type+contract
    # key: ScVal vec hdr
    _, o = _read_u32(b, o); _, o = _read_u32(b, o); _, o = _read_u32(b, o)
    _, o = _read_u32(b, o); _, o = _read_xdr_bytes(b, o)      # symbol Anchor
    _, o = _read_u32(b, o); _, o = _read_xdr_bytes(b, o)      # receipt hash bytes
    o += 4                                                    # durability
    # val: ScVal map (type, optional-present flag, entry count)
    _, o = _read_u32(b, o); _, o = _read_u32(b, o); n, o = _read_u32(b, o)
    fields = {}
    for _ in range(n):
        _, o = _read_u32(b, o); name, o = _read_xdr_bytes(b, o)
        name = name.decode()
        t, o = _read_u32(b, o)
        if t == 5:    # u64
            fields[name] = struct.unpack(">Q", b[o:o+8])[0]; o += 8
        elif t == 3:  # u32
            fields[name], o = _read_u32(b, o)
        elif t == 13: # bytes
            v, o = _read_xdr_bytes(b, o); fields[name] = v.hex()
        elif t == 18: # address
            kind, o = _read_u32(b, o)
            if kind == 0:  # account: PublicKey type word + ed25519
                o += 4
                payload = bytes([48]) + b[o:o+32]
                crc = binascii.crc_hqx(payload, 0)
                fields[name] = base64.b32encode(
                    payload + struct.pack("<H", crc)).decode().rstrip("=")
                o += 32
            else:
                fields[name] = b[o:o+32].hex(); o += 32
        else:
            raise ValueError(f"unsupported ScVal type {t}")
    verdicts = ["SETTLED", "FAILED", "POLICY_BREACH", "SETTLED_NO_PAYMENT"]
    if "verdict" in fields:
        fields["verdict_label"] = verdicts[fields["verdict"]] if fields["verdict"] < 4 else "?"
    return fields

def read_anchor(network, receipt_hash_hex, contract=ANCHOR_CONTRACT):
    """Read back an anchored receipt from Soroban RPC. None if absent."""
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "getLedgerEntries",
                       "params": {"keys": [anchor_ledger_key(contract, receipt_hash_hex)]}}).encode()
    req = urllib.request.Request(SOROBAN_RPC[network], data=body,
        headers={"Content-Type": "application/json", "User-Agent": "orbit-receipt/0.2"})
    with urllib.request.urlopen(req, timeout=20) as r:
        resp = json.load(r)
    entries = (resp.get("result") or {}).get("entries") or []
    if not entries:
        return None
    out = parse_anchor_value(entries[0]["xdr"])
    out["last_modified_ledger"] = entries[0].get("lastModifiedLedgerSeq")
    out["contract"] = contract
    return out


def build_receipt(network, tx_hash, cap=None, allowlist=None, cap_specs=None):
    base = HORIZON[network]
    tx = fetch(f"{base}/transactions/{tx_hash}")
    ops = fetch(f"{base}/transactions/{tx_hash}/operations?limit=200")["_embedded"]["records"]
    legs = payment_legs(ops)
    for leg in legs:
        leg["classification"] = classify_leg(leg, tx.get("source_account"), len(legs))
    caps = parse_caps(cap, cap_specs)
    checks = []
    verdict = "SETTLED" if tx.get("successful") else "FAILED"
    if caps and tx.get("successful"):
        for leg in legs:
            if leg["amount"] is None:
                continue
            limit = caps.get(leg["asset"], caps.get("*"))
            if limit is not None and Decimal(str(leg["amount"])) > limit:
                checks.append(f"OVER_CAP {leg['amount']} {leg['asset']} > {cap_str(limit)} {leg['asset']}")
                verdict = "POLICY_BREACH"
    if allowlist and tx.get("successful"):
        for leg in legs:
            if leg["to"] and leg["to"] not in allowlist:
                checks.append(f"NOT_ALLOWLISTED {leg['to']}")
                verdict = "POLICY_BREACH"
    if not legs:
        checks.append("NO_PAYMENT_LEGS")
        if verdict == "SETTLED":
            verdict = "SETTLED_NO_PAYMENT"
    receipt = {
        "product": "OrbitReceipt",
        "version": 3,
        "policy": {"caps": {k: cap_str(v) for k, v in sorted(caps.items())} if caps else None, "allowlist": sorted(allowlist) if allowlist else None},
        "network": network,
        "tx_hash": tx_hash,
        "ledger": tx.get("ledger"),
        "created_at": tx.get("created_at"),
        "successful": tx.get("successful"),
        "source_account": tx.get("source_account"),
        "fee_charged_stroops": tx.get("fee_charged"),
        "memo": tx.get("memo"),
        "operation_count": tx.get("operation_count"),
        "payment_legs": legs,
        "policy_checks": checks,
        "verdict": verdict,
    }
    canonical = json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()
    receipt["receipt_sha256"] = hashlib.sha256(canonical).hexdigest()
    return receipt

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("tx_hash")
    ap.add_argument("--network", choices=HORIZON, default="testnet")
    ap.add_argument("--cap", type=Decimal, default=None, help="legacy per-leg cap for every asset")
    ap.add_argument("--cap-asset", action="append", default=None, metavar="ASSET:AMOUNT",
                    help="asset-aware cap, repeatable, e.g. --cap-asset USDC:1 --cap-asset XLM:5")
    ap.add_argument("--read-anchor", action="store_true",
                    help="also read back this receipt hash from the Soroban anchor contract")
    ap.add_argument("--allow", action="append", default=None, help="allowlisted recipient (repeatable)")
    ap.add_argument("--x402-challenge", default=None, metavar="FILE.json",
                    help="x402 PaymentRequired JSON (or bare PaymentRequirements) to bind: proves WHAT was bought, not just that payment settled")
    args = ap.parse_args()
    try:
        receipt = build_receipt(args.network, args.tx_hash, args.cap, args.allow, args.cap_asset)
    except urllib.error.HTTPError as e:
        print(json.dumps({"error": f"Horizon HTTP {e.code}", "tx_hash": args.tx_hash, "network": args.network}))
        return 2
    if args.x402_challenge:
        from x402_binding import bind
        with open(args.x402_challenge) as f:
            challenge = json.load(f)
        challenge = challenge.get("challenge") or challenge
        accepts = challenge.get("accepts") or [challenge]
        resource = challenge.get("resource")
        # pick the Stellar exact requirement if several are offered
        req = next((a for a in accepts if a.get("scheme") == "exact"
                    and str(a.get("network", "")).startswith("stellar:")), accepts[0])
        receipt["x402_binding"] = bind(receipt, req, resource)
    if args.read_anchor:
        try:
            receipt["anchor_readback"] = read_anchor(args.network, receipt["receipt_sha256"])
        except Exception as e:
            receipt["anchor_readback"] = {"error": f"anchor read-back failed: {e}"}
    print(json.dumps(receipt, indent=2))
    return 0

if __name__ == "__main__":
    sys.exit(main())
