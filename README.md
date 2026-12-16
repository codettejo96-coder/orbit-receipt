# OrbitReceipt — Did the agent actually pay?

Agents got wallets in 2026. Nobody got receipts.

**Live dashboard (auto-runs the proof):** https://codettejo96-coder.github.io/orbit-receipt/
**Repo:** https://github.com/codettejo96-coder/orbit-receipt
**Demo:** [docs/demo.mp4](docs/demo.mp4) (75s, facilitator proof first, router loop recorded)

![OrbitReceipt demo contact sheet](docs/demo-contact-sheet.png)

> **Proof in 30 seconds.** SDF's public x402 demo endpoint charged 0.01 USDC;
> its **third-party facilitator** settled on-chain (tx source != payer, fee
> sponsored); OrbitReceipt bound the settlement to the captured 402 challenge:
> **BOUND**, anchored on Soroban. Re-verify it live on the dashboard, or:
> `python3 verifier/orbit_receipt.py 56b4a0d246e4095ec5a84eeae12b9106bd13e913f138c22f6a48130772626803`
> Artifact: `docs/facilitator-proof.json` · payment ledger 6284401 ·
> binding `9a7f28bd…56fde` · anchor tx `75f08ba1…8ce58`.

OrbitReceipt is the public observatory + receipt verifier for x402 agent
payments on Stellar — the tracker the hackathon Ideas tab says does not exist
yet ("public trackers don't cover x402 and MPP payments on Stellar yet").
Scope honesty: x402 binding is built and proven below; MPP binding is
not built yet and is not claimed.
Three guardrails around every agent payment:

1. **Preflight GO/NO-GO** before signing: cap, payTo allowlist, asset/network
   sanity (`verifier/preflight.py`, MCP `preflight_payment`).
2. **Human receipt verdict** after settlement: who paid whom, how much,
   **SETTLED / FAILED / POLICY_BREACH** (asset-aware caps
   `--cap-asset USDC:1 --cap-asset XLM:5`), x402 signal classification
   (`likely_x402` = SEP-41 single transfer + facilitator-sponsored source +
   stablecoin micropayment; signal with reasons, never claimed as proof).
3. **BOUND binding**: feed the captured 402 challenge and prove *what was
   bought*, not just that money moved — exact amount to the atomic unit,
   payTo, network, scheme, known SAC asset + issuer. Verdict
   `BOUND` / `BOUND_ASSET_UNVERIFIED` / `MISMATCH`, plus a `binding_sha256`
   anchored on Soroban with web+CLI read-back: one anchor per hash,
   duplicates rejected by the contract, so a later rewrite is detectable
   against the anchored claim (trust model + TTL note below).

Why not just an explorer? Explorers show a transfer. They do not know the
402 challenge it was supposed to satisfy, your spending policy, or whether
the amount/payTo/asset match what the agent authorized — and they keep no
anchored, reproducible verdict. OrbitReceipt is that missing layer, as a
dashboard, a zero-dependency CLI/SDK, and an MCP server agents call directly.

Built from scratch during Stellar Hacks: Full Orbit (Dec 2026).

## OrbitRouter — from passive observer to active agent

Third-party payment agents have existed for years; their weakness is known:
blind first-pay (first 402 challenge wins), balance as the only policy,
retries at the same failing merchant, and no learning from settlement data.
OrbitReceipt renovates that loop into an active conductor:

`intent -> route -> pay -> receipt -> reputation -> route better`

`verifier/router.py` (SDK `route_payment`, MCP `route_payment`) ranks
candidate x402 challenges by **expected cost** (price / proven success
probability), **reputation earned only from verified BOUND receipts**,
tag fit (tepat sasaran), fee sponsorship and speed. It returns an
executable plan: pay-first merchant/facilitator, fallback chain, max
attempts inside budget, an idempotency key (retries never double-pay),
and the saving versus blind first-pay. Every receipt verdict feeds back
into history, so a merchant that fails is demoted and the next route
moves automatically — proven in `tests/test_router.py` (learning-loop
reroute test).

Motivation is built in, both sides: merchants/facilitators earn routing
priority and badge tiers (BRONZE/SILVER/GOLD) only by settling correctly;
agents send volume to the cheapest reliable endpoint, so price and
reliability compete openly instead of first-listed winning by default.

```sh
python3 verifier/router.py docs/route-example.json   # artifact: docs/route-proof.json
python3 tests/test_router.py                          # 4/4 PASS
python3 tests/test_router_loop.py                     # 3/3 PASS, recorded loop
```
Example honesty: candidate A is the real SDF demo challenge with its real
BOUND history; the pricier/over-cap candidates are illustrative. Router
saving on that example: 75% expected-cost versus blind first-pay. The
recorded living loop below replaces illustration with distinct real
merchants.

### Recorded living loop (distinct real merchants, not illustrative)

`scripts/router_loop.py` ran one full iteration on testnet and recorded
it in `docs/router-loop-proof.json`:

1. **Discover** — four distinct real merchants probed live, 402 challenge
   captured at runtime, median latency of 3 probes: SDF demo
   (`GCHEI4PQ…OR2W`, 0.01 USDC, 599ms), Stellar-Policy-Pay demo
   (`GDVIEIGD…6FO6`, 0.01, 974ms), Rail402 weather (`GBSVTVRQ…ELYP`,
   0.001, 666ms), Stellar Fortunes (`GBCKZHYG…7B`, 0.01, 683ms).
2. **Route** — intent protected-content/checkout-data, budget 0.05 USDC:
   SDF pay-first (78.8), Policy-Pay fallback (35.55); weather and fortune
   rejected on tag fit 0 — weather is cheaper but not a substitute
   (tepat sasaran beats blind cheapest).
3. **Pay + BOUND** — paid SDF demo 0.01 USDC, its third-party facilitator
   settled (tx `6a080a7968ee823da5b150405a0654c209ff81aa2c092dd30a54f22196dedff6`,
   ledger 6284648, `likely_x402`), binding
   `423b29ed925958764d3e99fb9c383f88fb6e9b58fe26a62abb49f80c6758f57f`
   **BOUND**, anchored tx
   `f6adbc16db7ee663c026b3c9e551cd27052cd3d77832cd46b90f54539f8a50d9`
   (ledger 6284651, read-back verified).
4. **History saved** — BOUND receipt appended to persistent
   `docs/router-history.json` (1 → 2 entries; seeded from the first
   facilitator-proof receipt).
5. **Route changes** — same candidates and latency, only the appended
   receipt differs: merchant reputation score 3 → 6 (ORBIT_BRONZE, 60%
   to SILVER), success probability 0.60 → 0.6333, expected cost
   0.0166667 → 0.0157903 USDC, route score 78.8 → 79.63, gap over the
   fallback widened. The facilitator rotated between settlements
   (channel pool), so merchant reputation is the durable signal — the
   loop learned that from data, not from a claim.

### Recorded decision flip (pay_first actually changes, generic executor)

`scripts/router_flip.py` removes the living loop's weakness — no winner
is named or asserted in the executor; exploration pays `route()`'s
current fallback, execution pays `route()`'s current pay-first, both by
id lookup through the same generic x402 pay path
(`docs/router-flip-proof.json`):

1. **Demotion first, real** — the first flip run explored the fallback
   Stellar-Policy-Pay demo and its settlement failed live: HTTP 503
   "Payment settlement is unavailable", recorded as a FAILED receipt in
   persistent history. Policy-Pay demoted: merchant score 0 → **-4
   (DEMOTED)**, success probability 0.5 → 0.4, expected cost
   0.02 → 0.025 USDC, and it stays last in every later ranking.
2. **Route before** — five distinct real merchants probed live; intent
   one paid data-API response (protected content / checkout data /
   7-day forecast), budget 0.05 USDC: SDF demo pay-first **76.97**,
   Rail402 Playground forecast fallback 63.55, Policy-Pay demoted last
   54.65; weather/fortune rejected on tag fit.
3. **Exploration learns** — labelled learning budget pays the fallback
   substitute Playground forecast (0.01 USDC each): three BOUND
   settlements (tx `25394612…`, `28494ef1…`, `39d6753e…`, all anchored,
   facilitator-settled), re-routing after each receipt:
   63.55 → 72.14 → 75.0 → **77.04**.
4. **Flip + execution** — pay-first flips **SDF demo → Playground
   forecast** on learned reputation alone (candidates/latency fixed;
   only appended receipts changed). The generic executor then pays the
   new pay-first substitute: tx
   `6f600a581fe65a171478d960d54576c5acd1a5e7eb61d6d151a62d081c3c6f81`
   **BOUND**, anchored (ledger 6284804). Final ranking: Playground
   **77.49 (ORBIT_SILVER, score 12)**, SDF 75.91, Policy-Pay 54.0
   DEMOTED. History 4 → 8 entries, saved after every payment.
   Offline proof: `python3 tests/test_router_flip.py` (4/4).

Cost scoring is proportional (`40 * cheapest / cost`), not a cliff, so
a close ranking moves by learned evidence instead of a 40-point jump.

## Who it is for

- **Agent operators** who must prove to a client that the agent paid the
  right endpoint the right amount — or catch it when it didn't.
- **Merchants / API sellers** verifying an agent's payment claim.
- **Judges and auditors** verifying any Stellar submission's tx hashes.
- **MCP agents** that need a guardrail tool before/after paying (below).

No keys. No custody. Read-only against Horizon; the only write is the
optional receipt anchor.

## Live proof (Stellar testnet)

- Receipt-anchor contract: `CCGDKDJXRD2LNRGT2SJ6R7DXZNEMLHOAXTW36QL7DO6IGMLDN32I53UC`
- Anchor transaction: `1c02d7be57f234ae846a51035ac60deb48af3aa2317b1fa996873643cc0bbec0 (anchor, ledger 6283684); create 3e62794e18d42da4c22305c5a605b1080211462b365662e026fbf08805c95e50; upload d28be7781122af5df86e0ce71c4e632e880dc88b7ee04b56698344ac7feb1a96`
- Sample verified settlement (real testnet Soroban transfer, 10 XLM):
  `0df975d23aa4540df8f62f797e40d260b09ab490ae8eb9c12084e87cf0192cbe`
  — verify it below, then re-run with `--cap 5` and watch the verdict
  flip to `POLICY_BREACH`.

## Third-party facilitator proof (merchant + facilitator are not us)

`examples/facilitator-proof/pay.mjs` pays SDF's public demo endpoint
(`https://stellar.org/x402-demo/api/protected/testnet`, 0.01 testnet USDC)
with the stock `@x402/stellar` client. The merchant's facilitator assembled,
sponsored and submitted the settlement — on-chain tx source
`GB7FDKSNH3KPFPP2WKDNYWCLKNZP5V6RJUDXVJIEC4WGCDRWFJWLVOM7` is not the payer.
`scripts/bind_facilitator_proof.py` then binds settlement to the captured
challenge (**BOUND**, classified `likely_x402` score 11) and anchors
`binding_sha256` on Soroban. Full artifact: `docs/facilitator-proof.json`.

- Payment tx: `56b4a0d246e4095ec5a84eeae12b9106bd13e913f138c22f6a48130772626803` (ledger 6284401)
- Anchor tx: `75f08ba135dc600d1291f2d4974fb631f7abacbc6552a25dc5d27f4af838ce58` (ledger 6284485)
- Binding: `9a7f28bd29d436a7d6d16ff140380c6555043dab5989eb68e1ef0b433fb56fde` verdict **BOUND**

## Third-party mainnet gallery (verified in the wild)

[docs/GALLERY.md](docs/GALLERY.md) — 8 settled mainnet receipts observed
live (3 `likely_x402`, 5 `possible_agent`, labels are signal not proof),
none created by this project, each with explorer link, verdict,
`receipt_sha256` and a one-line re-verify command; plus the honest
"why not an explorer / why not a guard tool" comparison. Regenerate:
`python3 scripts/make_gallery.py --network mainnet --limit 4000 --target 8`.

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

## MCP server + SDK (agents call this directly)

```sh
python3 mcp/orbit_receipt_mcp.py   # stdio MCP, zero dependencies
```
Tools: `preflight_payment` (GO/NO-GO before signing), `verify_receipt`,
`bind_x402`, `route_payment` (active routing), `observatory_scan`. Client config:
`{"mcpServers": {"orbit-receipt": {"command": "python3", "args": ["mcp/orbit_receipt_mcp.py"]}}}`

Python SDK (`verifier/sdk.py`): `verify_receipt()`, `bind_x402()`,
`preflight_payment()`, `route_payment()` — stdlib only.

## How to run (judges: start here)

```sh
sh scripts/run_all_tests.sh   # every offline test, one command, zero dependencies (no lockfile needed: stdlib only)

# 1. Verifier CLI — Python 3, zero dependencies
python3 verifier/orbit_receipt.py 0df975d23aa4540df8f62f797e40d260b09ab490ae8eb9c12084e87cf0192cbe
python3 verifier/orbit_receipt.py 0df975d23aa4540df8f62f797e40d260b09ab490ae8eb9c12084e87cf0192cbe --cap 5
python3 tests/test_verifier.py        # 6/6 PASS
python3 tests/test_x402_binding.py    # 7/7 PASS
python3 tests/test_preflight_mcp.py   # 4/4 PASS (preflight + MCP stdio)

# 1b. Bind the x402 challenge: prove WHAT was bought (BOUND verdict)
python3 verifier/orbit_receipt.py 0df975d23aa4540df8f62f797e40d260b09ab490ae8eb9c12084e87cf0192cbe --x402-challenge docs/x402-challenge.example.json

# 1c. Mainnet works too — third-party likely_x402 settlement found live by
# the observatory (5 USDC, facilitator-sponsored source, ledger 66030908)
python3 verifier/orbit_receipt.py 745c24cbd2e877e1ed0eef849be0aa288124bcd03acbc462b15df1764d77a723 --network mainnet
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

The contract (`contracts/receipt-anchor`) stores one record
per receipt hash: reporter, tx hash, verdict code, ledger, timestamp.
`get(receipt_hash)` reads it back; `count()` is the registry size.

## Honest limits

- Verdicts are only as good as Horizon data and the policy you pass in;
  OrbitReceipt proves *what settled*, not *why*.
- x402 binding checks the challenge you feed it; endpoint *discovery*
  (crawling 402 endpoints) is not built. Horizon legs carry asset
  code/issuer, not the SAC contract id: well-known SACs (testnet/mainnet
  USDC, native XLM) are mapped and issuer-checked; an unknown contract-id
  asset is reported `BOUND_ASSET_UNVERIFIED` — never claimed as checked.
- The classifier is a heuristic signal. Ground truth so far: the
  facilitator settlement above scores `likely_x402` (11), our self-dealt
  loop scores `possible_agent` (5). Precision/recall on a labelled corpus
  is future work; labels always carry their reasons.
- Anchors live in Soroban persistent storage; TTL extension policy is
  roadmap item 3 — an anchor is a reporter's claim, not eternal truth.
- Anchor contract is on testnet; verifier + observatory already read
  mainnet live. Mainnet anchor is a redeploy, not a redesign.

## Roadmap

1. Indexed facilitator/merchant leaderboard (today: live scan).
2. x402 endpoint discovery (today: bind a challenge you supply).
3. Mainnet anchor redeploy + TTL extension policy for anchors.
4. Labelled classifier corpus (precision/recall), embeddable verified badge
   (permalink receipts already live: dashboard `?tx=&net=&cap=`).

MIT licensed. Built during Stellar Hacks: Full Orbit (Dec 2026).

## Anchor a receipt yourself

```sh
pip install stellar-sdk
STELLAR_SECRET=S... python3 scripts/anchor_receipt.py <receipt_sha256> <tx_hash> <verdict_code> <ledger>
# verdict codes: 0 SETTLED, 1 FAILED, 2 POLICY_BREACH, 3 SETTLED_NO_PAYMENT
```

Explorer: https://stellar.expert/explorer/testnet/contract/CCGDKDJXRD2LNRGT2SJ6R7DXZNEMLHOAXTW36QL7DO6IGMLDN32I53UC
Demo video: docs/demo.mp4

Trust model, stated plainly: an anchor is a *reporter's claim*
(receipt hash + verdict + ledger), not a universal truth oracle. Anyone can
re-run the verifier on the same tx hash and policy and check the hash matches.

## Observatory (who is getting paid right now?)

```sh
python3 verifier/observatory.py --network testnet --limit 200
python3 tests/test_observatory.py   # 1/1 PASS
node tests/test_web_parity.js       # 8/8 PASS, web receipt + BOUND binding hash == CLI
```

Live scan of the most recent Horizon operations: top recipients
(facilitators/merchants), top payers (agents), settled vs failed legs,
volume per asset, recent settlements/failures, plus the agent-signal
split (likely x402 vs possible agent vs other) and top facilitators. The web dashboard has the
same scan built in — click any settlement to verify its receipt. Web and
CLI receipts are canonical-JSON identical, so `receipt_sha256` matches
byte-for-byte across both.
