# OrbitReceipt — Did the agent actually pay?

Agents got wallets in 2026. Nobody got receipts.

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

## How to run (judges: start here)

```sh
# 1. Verifier CLI — Python 3, zero dependencies
python3 verifier/orbit_receipt.py 0df975d23aa4540df8f62f797e40d260b09ab490ae8eb9c12084e87cf0192cbe
python3 verifier/orbit_receipt.py 0df975d23aa4540df8f62f797e40d260b09ab490ae8eb9c12084e87cf0192cbe --cap 5
python3 tests/test_verifier.py        # 6/6 PASS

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
- x402/MPP endpoint metadata (which API was bought) lives off-chain in
  the HTTP exchange; the receipt proves the payment leg, and the anchor
  binds it to the operator's claim. Endpoint discovery is next.
- Testnet deployment; mainnet is a config change, not a redesign.

## Roadmap

1. Facilitator/merchant leaderboard from indexed settlements.
2. Failed-settlement feed (agents that tried to pay and couldn't).
3. x402 endpoint metadata binding (402 challenge hash in the receipt).
4. Mainnet anchor + public dashboard.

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
node tests/test_web_parity.js       # 5/5 PASS, web receipt hash == CLI
```

Live scan of the most recent Horizon operations: top recipients
(facilitators/merchants), top payers (agents), settled vs failed legs,
volume per asset, recent settlements/failures, plus the agent-signal
split (likely x402 vs possible agent vs other) and top facilitators. The web dashboard has the
same scan built in — click any settlement to verify its receipt. Web and
CLI receipts are canonical-JSON identical, so `receipt_sha256` matches
byte-for-byte across both.
