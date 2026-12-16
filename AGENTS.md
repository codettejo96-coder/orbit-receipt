# OrbitReceipt — run instructions for judges/agents
- Verifier: `python3 verifier/orbit_receipt.py <tx_hash> [--network testnet|mainnet] [--cap N] [--cap-asset USDC:1] [--allow G...] [--read-anchor] [--x402-challenge docs/x402-challenge.example.json]`
- Tests: `python3 tests/test_verifier.py` and `cargo test -p receipt-anchor`
- Web: `python3 -m http.server 8000 --directory web`
- Contract build: `stellar contract build --package receipt-anchor` (wasm32v1-none)
- No secrets, no env vars required. Horizon public endpoints only.
- Observatory: `python3 verifier/observatory.py [--network testnet|mainnet] [--limit N]`
- Parity test: `node tests/test_web_parity.js`; observatory test: `python3 tests/test_observatory.py`
- x402 binding tests: `python3 tests/test_x402_binding.py`
- MCP: `python3 mcp/orbit_receipt_mcp.py` (tools preflight_payment, verify_receipt, bind_x402, observatory_scan)
- SDK: `verifier/sdk.py` verify_receipt/bind_x402/preflight_payment
- Facilitator proof: `examples/facilitator-proof/pay.mjs` then `scripts/bind_facilitator_proof.py`; artifact `docs/facilitator-proof.json`
- Tests: `python3 tests/test_preflight_mcp.py` (4/4), web parity 8/8 incl. BOUND binding

- Router: `python3 verifier/router.py docs/route-example.json`; tests `python3 tests/test_router.py` (4/4); MCP tool `route_payment`
- Router living loop: `scripts/router_loop.py` (needs node deps in examples/facilitator-proof, stellar-sdk, STELLAR_SECRET or STELLAR_IDENTITY_TOML testnet payer); artifacts `docs/router-loop-proof.json` + persistent `docs/router-history.json`; offline test `python3 tests/test_router_loop.py` (3/3). Each rerun pays another 0.01 testnet USDC to SDF demo and appends one BOUND history entry.
- Router decision flip: `scripts/router_flip.py` (generic executor, no winner asserted; exploration pays fallback substitute, execution pays route pay-first); artifacts `docs/router-flip-proof.json` + persistent `docs/router-history.json`; offline test `python3 tests/test_router_flip.py` (4/4). Recorded flip: SDF 76.97 -> Playground forecast 77.04 after 3 exploration BOUND; Policy-Pay DEMOTED -4 from live 503 settlement failure.
