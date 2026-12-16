#!/usr/bin/env python3
"""Pre-flight guard: should the agent pay this x402 challenge at all?

The x402 spending bound today is the account balance; there is no policy
layer in the protocol. OrbitReceipt preflight is that layer, before any
auth entry is signed: scheme/network/asset sanity, asset-aware cap,
payTo allowlist, fee-sponsorship expectation. Verdict GO / NO-GO with
explicit reasons. Decimal only, zero dependencies.
"""
from decimal import Decimal, InvalidOperation
from x402_binding import KNOWN_SAC

NETWORKS = {"stellar:testnet", "stellar:pubnet"}


def preflight(challenge: dict, caps: dict | None = None,
              allowlist: list | None = None, decimals: int = 7) -> dict:
    """challenge: PaymentRequired dict (with accepts[]) or bare requirements.
    caps: {asset_code_or_*: max_human_amount}. allowlist: payTo addresses."""
    accepts = challenge.get("accepts") or [challenge]
    req = next((a for a in accepts if a.get("scheme") == "exact"
                and str(a.get("network", "")).startswith("stellar:")), None)
    reasons, warnings = [], []
    if req is None:
        return {"verdict": "NO-GO", "reasons": ["NO_STELLAR_EXACT_REQUIREMENT"],
                "warnings": [], "requirements": None}
    if req.get("network") not in NETWORKS:
        reasons.append(f"UNKNOWN_NETWORK {req.get('network')}")
    try:
        amount = Decimal(str(req["amount"])) / (Decimal(10) ** decimals)
        if amount <= 0:
            reasons.append("NON_POSITIVE_AMOUNT")
    except (InvalidOperation, KeyError, TypeError):
        amount = None
        reasons.append("BAD_AMOUNT")
    asset = req.get("asset") or ""
    known = KNOWN_SAC.get(asset)
    code = known[0] if known else (asset if not asset.startswith("C") else None)
    if asset.startswith("C") and len(asset) == 56 and not known:
        warnings.append("UNKNOWN_SAC_ASSET verify contract id out of band")
    if caps and amount is not None:
        limit = caps.get(code, caps.get("*")) if code else caps.get("*")
        if limit is not None and amount > Decimal(str(limit)):
            reasons.append(f"OVER_CAP {amount} {code or asset} > {limit}")
    pay_to = req.get("payTo")
    if not pay_to:
        reasons.append("MISSING_PAYTO")
    elif allowlist and pay_to not in allowlist:
        reasons.append(f"PAYTO_NOT_ALLOWLISTED {pay_to}")
    extra = req.get("extra") or {}
    if extra.get("areFeesSponsored") is not True:
        warnings.append("FEES_NOT_SPONSORED payer also needs XLM for fees")
    timeout = req.get("maxTimeoutSeconds")
    if timeout is not None and (not isinstance(timeout, (int, float)) or timeout <= 0 or timeout > 3600):
        warnings.append(f"UNUSUAL_TIMEOUT {timeout}")
    return {"verdict": "NO-GO" if reasons else "GO", "reasons": reasons,
            "warnings": warnings, "amount_human": str(amount) if amount is not None else None,
            "asset_code": code, "requirements": req,
            "resource": challenge.get("resource")}
