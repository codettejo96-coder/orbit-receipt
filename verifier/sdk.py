#!/usr/bin/env python3
"""OrbitReceipt SDK — three calls an agent operator actually needs.

    from sdk import verify_receipt, bind_x402, preflight_payment
    receipt = verify_receipt(tx_hash, network="testnet", cap_asset=["USDC:1"])
    binding = bind_x402(receipt, challenge)          # BOUND / MISMATCH
    decision = preflight_payment(challenge, caps={"USDC": "1"})  # GO / NO-GO

Zero dependencies (Python stdlib), read-only against Horizon.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from orbit_receipt import build_receipt, read_anchor  # noqa: E402
from x402_binding import bind  # noqa: E402
from preflight import preflight  # noqa: E402
from router import route as _route, reputation  # noqa: E402


def verify_receipt(tx_hash, network="testnet", cap=None, allowlist=None, cap_asset=None):
    return build_receipt(network, tx_hash, cap, allowlist, cap_asset)


def bind_x402(receipt, challenge):
    challenge = challenge.get("challenge") or challenge
    accepts = challenge.get("accepts") or [challenge]
    req = next((a for a in accepts if a.get("scheme") == "exact"
                and str(a.get("network", "")).startswith("stellar:")), accepts[0])
    return bind(receipt, req, challenge.get("resource"))


def preflight_payment(challenge, caps=None, allowlist=None):
    return preflight(challenge, caps=caps, allowlist=allowlist)


def route_payment(intent, candidates, history=None, policy=None):
    """Active routing: cheapest reliable tepat-sasaran merchant first,
    fallback chain, idempotency key, reputation from BOUND receipts."""
    return _route(intent, candidates, history, policy)


__all__ = ["verify_receipt", "bind_x402", "preflight_payment", "route_payment",
           "reputation", "read_anchor"]
