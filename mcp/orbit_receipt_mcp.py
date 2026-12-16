#!/usr/bin/env python3
"""OrbitReceipt MCP server (stdio, zero dependencies).

Gives any MCP agent three guardrail tools around x402 payments on Stellar:
  preflight_payment  GO/NO-GO before signing a 402 challenge
  verify_receipt     human verdict for a settled tx hash
  bind_x402          BOUND/MISMATCH: did settlement match what was bought?
  observatory_scan   who is getting paid right now (live Horizon scan)

Run:  python3 mcp/orbit_receipt_mcp.py
MCP client config:
  {"mcpServers": {"orbit-receipt": {"command": "python3",
    "args": ["mcp/orbit_receipt_mcp.py"]}}}
Read-only. No keys, no custody, no signing — the agent keeps its wallet,
OrbitReceipt keeps it honest.
"""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "verifier"))
from sdk import verify_receipt, bind_x402, preflight_payment, route_payment  # noqa: E402
from observatory import scan  # noqa: E402

TOOLS = [
    {"name": "preflight_payment",
     "description": "GO/NO-GO before paying an x402 challenge: cap, allowlist, asset/network sanity. Call BEFORE signing any auth entry.",
     "inputSchema": {"type": "object", "required": ["challenge"], "properties": {
         "challenge": {"type": "object", "description": "x402 PaymentRequired JSON"},
         "caps": {"type": "object", "description": "asset code -> max human amount, e.g. {\"USDC\": \"1\"}"},
         "allowlist": {"type": "array", "items": {"type": "string"}}}}},
    {"name": "verify_receipt",
     "description": "Human receipt verdict for a Stellar tx hash: who paid whom, SETTLED/FAILED/POLICY_BREACH, x402 signal classification.",
     "inputSchema": {"type": "object", "required": ["tx_hash"], "properties": {
         "tx_hash": {"type": "string"},
         "network": {"type": "string", "enum": ["testnet", "mainnet"], "default": "testnet"},
         "cap_asset": {"type": "array", "items": {"type": "string"},
                       "description": "e.g. [\"USDC:1\", \"XLM:5\"]"}}}},
    {"name": "bind_x402",
     "description": "Prove WHAT was bought: bind a settled receipt to its captured 402 challenge. Verdict BOUND / BOUND_ASSET_UNVERIFIED / MISMATCH.",
     "inputSchema": {"type": "object", "required": ["tx_hash", "challenge"], "properties": {
         "tx_hash": {"type": "string"}, "challenge": {"type": "object"},
         "network": {"type": "string", "enum": ["testnet", "mainnet"], "default": "testnet"}}}},
    {"name": "route_payment",
     "description": "Active agent routing: rank candidate x402 challenges by expected cost, BOUND-receipt reputation, tag fit; returns pay-first plan, fallback chain, idempotency key, saving vs blind first-pay.",
     "inputSchema": {"type": "object", "required": ["intent", "candidates"], "properties": {
         "intent": {"type": "object"}, "candidates": {"type": "array"},
         "history": {"type": "array"}, "policy": {"type": "object"}}}},
    {"name": "observatory_scan",
     "description": "Live scan of recent Horizon operations: top recipients/facilitators, settled vs failed, likely-x402 signal split.",
     "inputSchema": {"type": "object", "properties": {
         "network": {"type": "string", "enum": ["testnet", "mainnet"], "default": "testnet"},
         "limit": {"type": "integer", "default": 200}}}},
]


def call_tool(name, args):
    if name == "preflight_payment":
        return preflight_payment(args["challenge"], caps=args.get("caps"),
                                 allowlist=args.get("allowlist"))
    if name == "verify_receipt":
        return verify_receipt(args["tx_hash"], network=args.get("network", "testnet"),
                              cap_asset=args.get("cap_asset"))
    if name == "bind_x402":
        receipt = verify_receipt(args["tx_hash"], network=args.get("network", "testnet"))
        return {"receipt": receipt, "binding": bind_x402(receipt, args["challenge"])}
    if name == "route_payment":
        return route_payment(args["intent"], args["candidates"],
                             history=args.get("history"), policy=args.get("policy"))
    if name == "observatory_scan":
        return scan(args.get("network", "testnet"), int(args.get("limit", 200)))
    raise ValueError(f"unknown tool {name}")


def handle(msg):
    method, mid = msg.get("method"), msg.get("id")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": msg.get("params", {}).get("protocolVersion", "2024-11-05"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "orbit-receipt", "version": "1.0.0"}}}
    if method == "notifications/initialized":
        return None
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = msg.get("params", {})
        try:
            out = call_tool(params.get("name"), params.get("arguments") or {})
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": json.dumps(out, indent=2)}],
                "structuredContent": out, "isError": False}}
        except Exception as e:
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": f"error: {e}"}], "isError": True}}
    if mid is not None:
        return {"jsonrpc": "2.0", "id": mid,
                "error": {"code": -32601, "message": f"method not found: {method}"}}
    return None


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            resp = handle(json.loads(line))
        except Exception as e:
            resp = {"jsonrpc": "2.0", "id": None,
                    "error": {"code": -32700, "message": str(e)}}
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
