#!/bin/sh
# One command for judges: every offline test, zero dependencies.
set -e
cd "$(dirname "$0")/.."
python3 tests/test_verifier.py
python3 tests/test_x402_binding.py
python3 tests/test_observatory.py
python3 tests/test_preflight_mcp.py
python3 tests/test_router.py
python3 tests/test_router_loop.py
python3 tests/test_router_flip.py
node tests/test_web_parity.js
echo "ALL TESTS PASS"
