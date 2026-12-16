import json, os, subprocess, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "verifier"))
from preflight import preflight

CH = {"x402Version": 2, "resource": {"url": "https://stellar.org/x402-demo/api/protected/testnet"},
      "accepts": [{"scheme": "exact", "network": "stellar:testnet", "amount": "100000",
                   "asset": "CBIELTK6YBZJU5UP2WWQEUCYKLPU6AUNZ2BQ4WWFEIE3USCIHMXQDAMA",
                   "payTo": "GCHEI4PQEFJOA27MNZRPQNLGURS6KASW76X5UZCUZIXCOJLKXYCXOR2W",
                   "maxTimeoutSeconds": 300, "extra": {"areFeesSponsored": True}}]}

def test_preflight_go_under_cap():
    d = preflight(CH, caps={"USDC": "1"})
    assert d["verdict"] == "GO" and d["amount_human"] == "0.01", d

def test_preflight_no_go_over_cap_and_allowlist():
    assert preflight(CH, caps={"USDC": "0.001"})["verdict"] == "NO-GO"
    assert preflight(CH, allowlist=["GOTHER"])["verdict"] == "NO-GO"

def test_preflight_no_go_wrong_network():
    bad = json.loads(json.dumps(CH)); bad["accepts"][0]["network"] = "eip155:8453"
    assert preflight(bad)["verdict"] == "NO-GO"

def test_mcp_initialize_list_call():
    root = os.path.join(os.path.dirname(__file__), "..")
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "preflight_payment", "arguments": {"challenge": CH, "caps": {"USDC": "1"}}}},
    ]
    out = subprocess.run([sys.executable, os.path.join(root, "mcp/orbit_receipt_mcp.py")],
                         input="\n".join(json.dumps(m) for m in msgs),
                         capture_output=True, text=True, timeout=30)
    lines = [json.loads(l) for l in out.stdout.strip().splitlines()]
    assert lines[0]["result"]["serverInfo"]["name"] == "orbit-receipt", lines
    names = [t["name"] for t in lines[1]["result"]["tools"]]
    assert names == ["preflight_payment", "verify_receipt", "bind_x402", "route_payment", "observatory_scan"], names
    assert lines[2]["result"]["structuredContent"]["verdict"] == "GO", lines[2]

if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn(); print("PASS", name)
    print("4/4 PASS")
