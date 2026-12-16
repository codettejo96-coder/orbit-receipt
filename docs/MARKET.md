# OrbitReceipt market analysis — who actually transacts, verified on mainnet

Generated 2026-12-16 by `scripts/market_scan.py` (re-runnable, read-only,
zero dependencies). Raw data: [`market.json`](market.json). Labels are
heuristic signal with reasons, **not proof** a payment was x402/MPP.
None of these transactions was created by this project.

## The honest headline

The agent-payment market on Stellar mainnet is **real but nascent and
bursty** — and OrbitReceipt has **zero known external users** today.
We do not claim otherwise. What we can prove is who the market's actors
are, that they transact repeatedly, and that nobody publishes the public
receipt layer for them (the hackathon Ideas tab states this gap itself).

## Snapshot: 20,000 recent mainnet operations (105 seconds)

12,431 payment legs extracted.

| Signal | Legs | Settled | Failure rate | Stablecoin volume settled | Median amount | Unique payers / merchants / facilitators |
|---|---:|---:|---:|---:|---:|---|
| `likely_x402` | 30 | 30 | **0.0%** | 2,631.69 | 0.37 | 16 / 17 / 12 |
| `possible_agent` | 142 | 126 | 11.3% | 10,517.45 | 0.60 | 51 / 63 / 11 |
| `other` | 12,259 | 10,218 | 16.7% | 370,107.40 | 20.58 | 202 / 9,303 / 0 |

Reading: facilitator-sponsored SEP-41 settlements (the x402 exact shape)
settle reliably — 30/30 — at micropayment medians (0.37 stablecoin),
while the undifferentiated payment stream fails 16.7% of legs. That
reliability gap is exactly what a receipt/preflight layer exists to make
visible per payment, before and after signing.

Stablecoin micropayments ≤ 1: 80 settled legs in the window.

## Repeat actors = the real users of these rails

In one 105-second window, agent-signal settlements already show repeat
behavior, not one-off noise:

- **Facilitators:** 18 unique, **13 repeat (≥2 settlements)**. Top:
  `GASOUE…2PM` (20 settlements), `GBGNZT…GZ` (10, 618.93 stablecoin),
  `GCULRX…UB` (7, 6,061.91 stablecoin).
- **Merchants:** 70 unique, **28 repeat**. Top: `GCAQSQ…DSC` (17
  settlements, small tickets), `GBQZIO…CVA` (12).
- **Payers:** 59 unique, **23 repeat**. Top: `GAUA7X…NJU` (28
  settlements, 9.07 stablecoin total — classic agent micropayment
  cadence), `GAXKIZ…VT` (14).

These accounts are users of Stellar payment rails, **not** OrbitReceipt
users. They are the named, reachable first market: facilitators who
sponsor settlements, merchants receiving agent micropayments, and
operators whose agents pay repeatedly and must prove it to clients.

## Sampled day: 12 ledgers spread over ~24h

One full ledger sampled every ~2 hours (413–991 operations each):

- `likely_x402` settled per sampled ledger: **0 in 10 of 12 samples**,
  9 in one, 1 in another. Mean 0.83/ledger.
- `possible_agent` settled: 1–86 per sample, mean 13.33 (one burst
  ledger of 86 micropayments).
- Stablecoin micropayments ≤ 1: 0–85 per sample, mean 12.75.

Conclusion a judge can re-run: x402-shaped mainnet traffic arrives in
batches from a small set of facilitators, not as a steady stream. Any
daily extrapolation (mean × ~17,280 ledgers/day) is therefore stated in
`market.json` with min/max and **not** used as a headline claim. The
market is early — which is why the public tracker does not exist yet,
and why building it now, against real third-party receipts
([`GALLERY.md`](GALLERY.md): 8 settled mainnet receipts, re-verifiable
one command each), is the wedge.

## Named ecosystem (who OrbitReceipt serves first)

- **Facilitators:** OpenZeppelin Channels / Build on Stellar Relayer
  (mainnet + testnet x402 facilitator named in Stellar docs), Coinbase
  x402 facilitator (testnet), community facilitators; SDF's public demo
  endpoint, whose third-party facilitator settlement OrbitReceipt already
  bound BOUND and anchored (`facilitator-proof.json`).
- **Merchants / API sellers** using x402 middleware + Bazaar discovery:
  they need to verify an agent's payment claim against the 402 challenge
  they issued — `bind_x402` does exactly this.
- **Agent operators** running capped spenders: `preflight_payment`
  GO/NO-GO before signing, receipt verdict after, via MCP tools their
  agents call directly.
- **Auditors / judges** verifying any submission's tx hashes.

## Traction we claim, and traction we refuse to fake

Claimed, all re-runnable: third-party facilitator BOUND proof anchored
on Soroban; 8 third-party mainnet receipts in the gallery; this market
scan; MCP server + SDK + CLI + live dashboard as adoption surfaces.

Not claimed: external users, integrations, stars, or volume of our own.
No fake engagement, no self-dealt "users", no bought activity. The next
legitimate traction steps are publishing this analysis with the repo,
submitting to the hackathon, and outreach to facilitator/merchant
operators — each only with the project owner's approval.

## Reproduce

```sh
python3 scripts/market_scan.py --limit 20000 --sample-day --out docs/market.json
python3 scripts/make_gallery.py --network mainnet --target 8
```
