# OrbitReceipt — run instructions for judges/agents
- Verifier: `python3 verifier/orbit_receipt.py <tx_hash> [--network testnet|mainnet] [--cap N] [--cap-asset USDC:1] [--allow G...] [--read-anchor] [--x402-challenge docs/x402-challenge.example.json]`
- Tests: `python3 tests/test_verifier.py` and `cargo test -p receipt-anchor`
- Web: `python3 -m http.server 8000 --directory web`
- Contract build: `stellar contract build --package receipt-anchor` (wasm32v1-none)
- No secrets, no env vars required. Horizon public endpoints only.
- Observatory: `python3 verifier/observatory.py [--network testnet|mainnet] [--limit N]`
- Parity test: `node tests/test_web_parity.js`; observatory test: `python3 tests/test_observatory.py`
- x402 binding tests: `python3 tests/test_x402_binding.py`
