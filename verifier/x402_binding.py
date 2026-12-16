#!/usr/bin/env python3
"""x402 metadata binding for OrbitReceipt.

Gap it closes: the receipt proves the payment leg settled, but not WHAT was
bought. x402 v2 on Stellar (scheme `exact`, networks `stellar:testnet` /
`stellar:pubnet`, SEP-41 Soroban tokens only) names the terms in
PaymentRequirements: {scheme, network, amount (atomic units, string),
asset (Soroban token contract id), payTo, maxTimeoutSeconds,
extra.areFeesSponsored}. This module hashes that challenge canonically and
checks a settled OrbitReceipt leg against it, producing a binding hash that
can be anchored next to the receipt hash.

Honest limit: Horizon payment legs carry asset code/issuer, not the SAC
contract id, so when requirements.asset is a contract id (C...) the asset
check is reported UNVERIFIED unless the caller supplies the known
contract-id -> code mapping. We never claim a check we did not perform.
Zero dependencies. Decimal arithmetic only (no float money).
"""
import hashlib, json
from decimal import Decimal

NETWORK_MAP = {"testnet": "stellar:testnet", "mainnet": "stellar:pubnet"}

# Well-known SAC contract ids -> (asset code, issuer). Sources: Stellar
# developer docs "x402 on Stellar" (testnet USDC) and the x402 Stellar
# exact-scheme examples (mainnet USDC, native SAC). A caller-supplied
# asset_contract_map overrides these; unknown SAC ids stay UNVERIFIED.
KNOWN_SAC = {
    "CBIELTK6YBZJU5UP2WWQEUCYKLPU6AUNZ2BQ4WWFEIE3USCIHMXQDAMA":
        ("USDC", "GBBD47IF6LWK7P7MDEVSCWR7DPUWV3NY3DTQEVFL4NAT4AQH3ZLLFLA5"),
    "CCW67TSZV3SSS2HXMBQ5JFGCKJNXKZM7UQUWUZPUTHXSTZLEO7SJMI75":
        ("USDC", "GA5ZSEJYB37JRC5AVCIA5MOP4RHTM335X2KGX3IHOJAPP5RE34K4KZVN"),
    "CDLZFC3SYJYDZT7K67VZ75HPJVIEUVNIXF47ZG2FB2RMQQVU2HHGCYSC":
        ("XLM", None),
}


def canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def challenge_hash(payment_required: dict) -> str:
    """SHA-256 of the canonical x402 PaymentRequired / PaymentRequirements."""
    return hashlib.sha256(canonical(payment_required)).hexdigest()


def bind(receipt: dict, requirements: dict, resource: dict | None = None,
         decimals: int = 7, asset_contract_map: dict | None = None) -> dict:
    """Check a settled receipt's legs against x402 `exact` requirements.

    Returns verdict BOUND / BOUND_ASSET_UNVERIFIED / MISMATCH with explicit
    per-check results and a binding_sha256 over (receipt, challenge, verdict).
    Exact scheme: settled amount must EQUAL the authorized amount.
    """
    checks, passed, asset_unverified = [], [], False
    if requirements.get("scheme") != "exact":
        checks.append(f"UNSUPPORTED_SCHEME {requirements.get('scheme')}")
    else:
        passed.append("SCHEME_EXACT")
    want_net = NETWORK_MAP.get(receipt.get("network"))
    if requirements.get("network") != want_net:
        checks.append(f"NETWORK_MISMATCH {requirements.get('network')} != {want_net}")
    else:
        passed.append("NETWORK_MATCH")
    if receipt.get("verdict") not in ("SETTLED", "POLICY_BREACH"):
        checks.append(f"NOT_SETTLED verdict={receipt.get('verdict')}")
    else:
        passed.append("SETTLED_ON_LEDGER")
    try:
        want_amount = Decimal(str(requirements["amount"])) / (Decimal(10) ** decimals)
    except Exception:
        want_amount = None
        checks.append("BAD_AMOUNT in requirements")
    pay_to = requirements.get("payTo")
    asset = requirements.get("asset") or ""
    matched = None
    for leg in receipt.get("payment_legs", []):
        if leg.get("amount") is None or leg.get("to") != pay_to:
            continue
        if want_amount is not None and Decimal(leg["amount"]) != want_amount:
            continue
        matched = leg
        break
    if matched is None:
        checks.append(f"NO_LEG_MATCHES payTo={pay_to} amount={want_amount}")
    else:
        passed += ["PAYTO_MATCH", "AMOUNT_EXACT_ATOMIC"]
        if asset.startswith("C") and len(asset) == 56:  # SAC contract id
            known = (asset_contract_map or {}).get(asset, KNOWN_SAC.get(asset))
            if known is None:
                asset_unverified = True
                checks.append("ASSET_CONTRACT_UNVERIFIED Horizon leg has no SAC id; supply asset_contract_map")
            else:
                code, issuer = known if isinstance(known, (tuple, list)) else (known, None)
                if code != matched.get("asset"):
                    checks.append(f"ASSET_MISMATCH {code} != {matched.get('asset')}")
                elif issuer and matched.get("asset_issuer") not in (None, issuer):
                    checks.append(f"ASSET_ISSUER_MISMATCH {issuer} != {matched.get('asset_issuer')}")
                else:
                    passed.append("ASSET_SAC_KNOWN_ISSUER_MATCH")
        elif asset and asset != matched.get("asset"):
            checks.append(f"ASSET_MISMATCH {asset} != {matched.get('asset')}")
        elif asset:
            passed.append("ASSET_MATCH")
    hard = [c for c in checks if not c.startswith("ASSET_CONTRACT_UNVERIFIED")]
    verdict = "MISMATCH" if hard else ("BOUND_ASSET_UNVERIFIED" if asset_unverified else "BOUND")
    binding = {
        "product": "OrbitReceipt x402 binding",
        "version": 1,
        "receipt_sha256": receipt.get("receipt_sha256"),
        "tx_hash": receipt.get("tx_hash"),
        "challenge_sha256": challenge_hash(
            {"resource": resource, "requirements": requirements} if resource else requirements),
        "resource": resource,
        "requirements": requirements,
        "matched_leg": matched,
        "checks": checks,
        "checks_passed": passed,
        "verdict": verdict,
    }
    binding["binding_sha256"] = hashlib.sha256(canonical(binding)).hexdigest()
    return binding
