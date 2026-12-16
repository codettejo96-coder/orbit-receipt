# OrbitReceipt — Did the agent actually pay?

Agents got wallets in 2026. Nobody got receipts.

**Live dashboard:** https://codettejo96-coder.github.io/orbit-receipt/
**Repo:** https://github.com/codettejo96-coder/orbit-receipt
**Demo (72s):** docs/demo.mp4

OrbitReceipt is an observatory + receipt verifier for agent payments on
Stellar (x402 / MPP era). Paste any Stellar transaction hash and get a
human verdict in one second:

- **Who paid whom, how much, which asset** — including Soroban token
  transfers decoded from balance changes, not just classic payments.
- **SETTLED / FAILED** — from the ledger, not from the agent's claim.
- **POLICY_BREACH** — when a payment leg exceeds your **asset-aware cap**
  (`--cap-asset USDC:1 --cap-asset XLM:5`) or pays outside your allowlist.
- **x402 signal classification** — every leg is labelled `likely_x402` /
  `possible_agent` / `other` from on-chain shape: SEP-41 single transfer +
  facilitator-sponsored source (tx source != payer) + stablecoin
  micropayment. Signal with reasons, never claimed as proof.
- **x402 metadata binding** — feed the 402 challenge
  (`--x402-challenge docs/x402-challenge.example.json`) and the receipt
  proves *what was bought*, not just that money moved: verdict
  `BOUND` / `BOUND_ASSET_UNVERIFIED` / `MISMATCH` (exact amount to the
  atomic unit, payTo, network, scheme), plus a `binding_sha256` over
  receipt + challenge that can be anchored next to the receipt hash.
- **Anchor read-back** — web and CLI (`--read-anchor`) read the anchored
  verdict/ledger/reporter back from Soroban RPC, zero-dependency XDR.
- **A receipt hash anchored on Soroban** — so the receipt cannot be
  quietly rewritten after a dispute starts. One anchor per hash;
  duplicates are rejected by the contract.

Built for Stellar Hacks: Full Orbit. The hackathon Ideas tab says it
plainly: *"public trackers don't cover x402 and MPP payments on Stellar
yet."* This is that tracker, starting with the receipt.

## Who it is for

- **Agent operators** who must prove to a client that the agent paid the
  right endpoint the right amount — or catch it when it didn't.
- **Merchants / API sellers** verifying an agent's payment claim.
- **Judges and auditors** verifying any Stellar submission's tx hashes.

No keys. No custody. Read-only against Horizon; the only write is the
optional receipt anchor.

## Live proof (Stellar testnet)

- Receipt-anchor contract: `CCGDKDJXRD2LNRGT2SJ6R7DXZNEMLHOAXTW36QL7DO6IGMLDN32I53UC`
- Anchor transaction: `1c02d7be57f234ae846a51035ac60deb48af3aa2317b1fa996873643cc0bbec0 (anchor, ledger 6283684); create 3e62794e18d42da4c22305c5a605b1080211462b365662e026fbf08805c95e50; upload d28be7781122af5df86e0ce71c4e632e880dc88b7ee04b56698344ac7feb1a96`
- Sample verified settlement (real testnet Soroban transfer, 10 XLM):
  `0df975d23aa4540df8f62f797e40d260b09ab490ae8eb9c12084e87cf0192cbe`
  — verify it below, then re-run with `--cap 5` and watch the verdict
  flip to `POLICY_BREACH`.

## Closed x402 loop proof (not a mock)

`scripts/x402_loop.py` runs the whole loop on testnet: local paid endpoint
answers **HTTP 402** with an x402 `exact` challenge -> agent pays via SEP-41
transfer -> endpoint verifies settlement binds BOUND on-chain, only then serves -> OrbitReceipt binds settlement to
challenge (**BOUND**) -> `binding_sha256` anchored on Soroban + read back.
Full artifact: `docs/x402-loop-proof.json`.

- Payment tx: `2f3316633ebb88d241a4e6ac5ed833768ffc0c856ceb6ec7c75a7fd10c03a67a` (ledger 6284330)
- Anchor tx: `9877f26fb020820287e69a32ad7ac21b75576ba36261050699fd72d5e1e06403` (ledger 6284332)
- Binding: `01d8cba42b3c8dd65182d3556423507f42c7656332ca114ea04e313d5bfa955a` verdict **BOUND**

Honest scope: the paid endpoint is self-hosted for this proof; the payment,
settlement, binding and anchor are real testnet chain events.

## How to run (judges: start here)

```sh
# 1. Verifier CLI — Python 3, zero dependencies
python3 verifier/orbit_receipt.py 0df975d23aa4540df8f62f797e40d260b09ab490ae8eb9c12084e87cf0192cbe
python3 verifier/orbit_receipt.py 0df975d23aa4540df8f62f797e40d260b09ab490ae8eb9c12084e87cf0192cbe --cap 5
python3 tests/test_verifier.py        # 6/6 PASS
python3 tests/test_x402_binding.py    # 6/6 PASS

# 1b. Bind the x402 challenge: prove WHAT was bought (BOUND verdict)
python3 verifier/orbit_receipt.py 0df975d23aa4540df8f62f797e40d260b09ab490ae8eb9c12084e87cf0192cbe --x402-challenge docs/x402-challenge.example.json

# 1c. Mainnet works too (real mainnet tx, ledger 66030726, SETTLED)
python3 verifier/orbit_receipt.py 36775a23b6144a3e97f77e991e63107b1ddaf36b481aa0b337ac8e86c419fe17 --network mainnet
python3 verifier/observatory.py --network mainnet --limit 200

# 2. Web dashboard — static, no build step
python3 -m http.server 8000 --directory web
# open http://localhost:8000

# 3. Soroban contract — Rust + Stellar CLI
cargo test -p receipt-anchor
stellar contract build --package receipt-anchor
```

## How it works

```
tx hash ──► Horizon (tx + operations)
        ──► payment legs (classic payments + Soroban balance-change transfers)
        ──► policy checks (cap, allowlist) ──► verdict
        ──► canonical JSON receipt ──► SHA-256
        ──► anchor(receipt_hash, tx_hash, verdict, ledger) on Soroban
```

The contract (`contracts/receipt-anchor`) stores one immutable record
per receipt hash: reporter, tx hash, verdict code, ledger, timestamp.
`get(receipt_hash)` reads it back; `count()` is the registry size.

## Honest limits

- Verdicts are only as good as Horizon data and the policy you pass in;
  OrbitReceipt proves *what settled*, not *why*.
- x402 binding checks the challenge you feed it; endpoint *discovery*
  (crawling 402 endpoints) is not built. Horizon legs carry asset
  code/issuer, not the SAC contract id, so a contract-id asset is
  reported `BOUND_ASSET_UNVERIFIED` unless a mapping is supplied —
  never claimed as checked.
- Anchor contract is on testnet; verifier + observatory already read
  mainnet live. Mainnet anchor is a redeploy, not a redesign.

## Roadmap

1. Indexed facilitator/merchant leaderboard (today: live scan).
2. x402 endpoint discovery (today: bind a challenge you supply).
3. Mainnet anchor redeploy.

MIT licensed. Built during Stellar Hacks: Full Orbit (Dec 2026).

## Anchor a receipt yourself

```sh
pip install stellar-sdk
STELLAR_SECRET=S... python3 scripts/anchor_receipt.py <receipt_sha256> <tx_hash> <verdict_code> <ledger>
# verdict codes: 0 SETTLED, 1 FAILED, 2 POLICY_BREACH, 3 SETTLED_NO_PAYMENT
```

Explorer: https://stellar.expert/explorer/testnet/contract/CCGDKDJXRD2LNRGT2SJ6R7DXZNEMLHOAXTW36QL7DO6IGMLDN32I53UC
Demo video: docs/demo.mp4

Trust model, stated plainly: an anchor is an immutable *reporter's claim*
(receipt hash + verdict + ledger), not a universal truth oracle. Anyone can
re-run the verifier on the same tx hash and policy and check the hash matches.

## Observatory (who is getting paid right now?)

```sh
python3 verifier/observatory.py --network testnet --limit 200
python3 tests/test_observatory.py   # 1/1 PASS
node tests/test_web_parity.js       # 7/7 PASS, web receipt hash == CLI
```

Live scan of the most recent Horizon operations: top recipients
(facilitators/merchants), top payers (agents), settled vs failed legs,
volume per asset, recent settlements/failures, plus the agent-signal
split (likely x402 vs possible agent vs other) and top facilitators. The web dashboard has the
same scan built in — click any settlement to verify its receipt. Web and
CLI receipts are canonical-JSON identical, so `receipt_sha256` matches
byte-for-byte across both.
