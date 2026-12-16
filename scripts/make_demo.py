#!/usr/bin/env python3
"""Reproducible OrbitReceipt demo builder (PIL slides -> ffmpeg).

Usage:  python3 scripts/make_demo.py [--out docs/demo.mp4]
First 30s = third-party facilitator proof card; rest = observatory/policy/
MCP/mainnet. Hashes copied from docs/facilitator-proof.json: merchant is
SDF's public x402 demo endpoint, settlement submitted+sponsored by its
facilitator (tx source != payer). We only signed the auth entry.
"""
import argparse, subprocess, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
W, H, FPS = 1280, 720, 10
BG, PANEL, INK, MUT = (7, 13, 26), (13, 26, 48), (235, 244, 255), (150, 172, 200)
CYAN, GREEN, AMBER, RED = (64, 224, 255), (74, 222, 128), (251, 191, 36), (248, 113, 113)

def font(size, bold=False, mono=False):
    names = (["DejaVuSansMono-Bold.ttf", "DejaVuSansMono.ttf"] if mono else
             ["DejaVuSans-Bold.ttf"] if bold else ["DejaVuSans.ttf"])
    for base in ("/usr/share/fonts/truetype/dejavu/", "/usr/share/fonts/"):
        for n in names:
            p = Path(base) / n
            if p.exists():
                return ImageFont.truetype(str(p), size)
    return ImageFont.load_default()

F = {k: font(*v) for k, v in {
    "title": (58, True), "h": (52, True), "sub": (27,), "body": (30,),
    "small": (23,), "mono": (23, False, True), "mono_b": (22, True, True),
    "big": (92, True), "tag": (19, True)}.items()}

STEPS = ["1  HTTP 402", "2  SETTLE", "3  BOUND", "4  ANCHOR"]

# (seconds, active_step_or_-1, kicker, headline, [(text, colour, mono)], footer)
SLIDES = [
 (5, -1, "ORBITRECEIPT  ·  STELLAR HACKS: FULL ORBIT",
  "Did the agent actually pay?",
  [("Third-party facilitator settlement — proof first, in 30 seconds.", CYAN, False),
   ("402 challenge  ->  SEP-41 settle  ->  BOUND  ->  Soroban anchor", GREEN, True),
   ("Real testnet chain events. Not a mock.", INK, False)],
  "Merchant + facilitator are third parties. We only signed the auth entry."),
 (6, 0, "STEP 1 / 4  ·  THE CHALLENGE",
  "HTTP 402 — exact terms, up front",
  [("GET stellar.org/x402-demo  ->  402 Payment Required", AMBER, True),
   ("scheme exact   network stellar:testnet", INK, True),
   ("amount 100000  (= 0.01 USDC, atomic units, fees sponsored)", INK, True),
   ("payTo  GCHEI4PQEFJOA27MNZRPQNLGURS6KASW76X5UZCUZIXCOJLKXYCXOR2W", MUT, True)],
  "The challenge is the contract: what was bought, for how much, to whom."),
 (6, 1, "STEP 2 / 4  ·  SETTLEMENT + FACILITATOR CHECK",
  "Facilitator settles on-chain",
  [("0.0100000 USDC   ledger 6284401   SETTLED", GREEN, True),
   ("tx 56b4a0d246e4095ec5a84eeae12b9106bd13e913f138c22f6a48130772626803", MUT, True),
   ("Facilitator GB7FDKSN...LVOM7 submitted + sponsored; source != payer", AMBER, False),
   ("=> classified likely_x402 (score 11) — signal with reasons.", INK, False)],
  "Ground truth: a real facilitator settlement, correctly labelled."),
 (6, 2, "STEP 3 / 4  ·  BINDING",
  "BOUND — money matched the purchase",
  [("Exact amount + payTo + network + scheme + USDC issuer all match.", GREEN, False),
   ("binding_sha256 9a7f28bd29d436a7d6d16ff140380c6555043dab5989eb68e1ef0b433fb56fde", MUT, True),
   ("HTTP 200 after payment; web + CLI binding hash identical.", CYAN, True)],
  "Not just 'money moved' — proof of WHAT was bought."),
 (7, 3, "STEP 4 / 4  ·  ANCHOR + READ-BACK",
  "Anchored on Soroban. Read back live.",
  [("anchor tx 75f08ba135dc600d1291f2d4974fb631f7abacbc6552a25dc5d27f4af838ce58", MUT, True),
   ("ledger 6284485   read-back verdict SETTLED, payment ledger 6284401", GREEN, True),
   ("contract CCGDKDJXRD2LNRGT2SJ6R7DXZNEMLHOAXTW36QL7DO6IGMLDN32I53UC", MUT, True),
   ("One anchor per hash; duplicates rejected by the contract.", INK, False)],
  "The receipt cannot be quietly rewritten after a dispute starts."),
 (8, -1, "OBSERVATORY  ·  WHO IS GETTING PAID RIGHT NOW?",
  "Live scan of agent payments",
  [("Top recipients (facilitators / merchants), top payers (agents).", INK, False),
   ("Every leg labelled likely_x402 / possible_agent / other — with reasons:", CYAN, False),
   ("SEP-41 single transfer + facilitator-sponsored source + stablecoin micro-pay.", MUT, True),
   ("Click any settlement in the dashboard to verify its receipt.", INK, False)],
  "python3 verifier/observatory.py --network testnet --limit 200"),
 (8, -1, "POLICY  ·  THE VERDICT CAN SAY NO",
  "Caps + allowlist -> POLICY_BREACH",
  [("Asset-aware caps:  --cap-asset USDC:1  --cap-asset XLM:5", CYAN, True),
   ("Sample settlement: 10 XLM, tx 0df975d2...0192cbe", INK, True),
   ("Re-run with --cap 5 and watch SETTLED flip to POLICY_BREACH.", RED, False),
   ("Soroban transfers decoded from balance changes, not just classic payments.", MUT, False)],
  "From the ledger, not from the agent's claim."),
 (8, -1, "MAINNET  ·  ALREADY READING LIVE",
  "Verifier + observatory run on mainnet",
  [("Third-party likely_x402 on mainnet: 5 USDC, ledger 66030908", GREEN, True),
   ("tx 745c24cbd2e877e1ed0eef849be0aa288124bcd03acbc462b15df1764d77a723", MUT, True),
   ("python3 verifier/observatory.py --network mainnet --limit 200", CYAN, True),
   ("Anchor is testnet today; mainnet anchor is a redeploy, not a redesign.", AMBER, False)],
  "Honest limits, stated plainly — in the demo, not just the README."),
 (8, -1, "AGENTS CALL IT  ·  MCP + SDK + CLI",
  "Preflight GO/NO-GO, then BOUND",
  [("MCP: preflight_payment / verify_receipt / bind_x402", CYAN, True),
   ("python3 mcp/orbit_receipt_mcp.py   # stdio, zero deps", CYAN, True),
   ("python3 tests/test_verifier.py        # 6/6 PASS", INK, True),
   ("37 tests PASS incl. web==CLI BOUND binding parity", INK, True),
   ("Dashboard auto-runs the BOUND proof — no clone needed.", MUT, False)],
  "No keys. No custody. Read-only against Horizon."),
 (7, -1, "ORBITROUTER  ·  DECISION FLIP, RECORDED LIVE",
  "Demotion -> exploration -> pay_first flips",
  [("Policy-Pay settlement failed live: HTTP 503 -> DEMOTED -4, stays last.", RED, False),
   ("Route: SDF 76.97 pay-first, Playground forecast fallback 63.55.", INK, True),
   ("Exploration pays fallback 3x 0.01 USDC -> 3x BOUND, anchored.", GREEN, True),
   ("Flip: Playground 77.04 > SDF 76.97. No winner asserted in code.", CYAN, True),
   ("Generic executor pays new winner tx 6f600a58... -> BOUND, SILVER.", GREEN, False)],
  "Artifact: docs/router-flip-proof.json  ·  history: docs/router-history.json"),
 (6, -1, "ORBITRECEIPT",
  "Agents got wallets. Now receipts.",
  [("402  ->  SETTLE  ->  BOUND  ->  ANCHOR   (first 30 seconds, real txs)", GREEN, True),
   ("github.com/codettejo96-coder/orbit-receipt", CYAN, True),
   ("codettejo96-coder.github.io/orbit-receipt", CYAN, True)],
  "Proof: docs/facilitator-proof.json  ·  MIT  ·  Stellar Hacks: Full Orbit"),
]

def wrap(draw, text, fnt, max_w):
    if draw.textlength(text, font=fnt) <= max_w:
        return [text]
    out, cur = [], ""
    for tok in text.split(" "):
        while draw.textlength(tok, font=fnt) > max_w:  # long hash: hard-split
            n = max(1, int(len(tok) * max_w / draw.textlength(tok, font=fnt)))
            if cur: out.append(cur); cur = ""
            out.append(tok[:n]); tok = tok[n:]
        trial = f"{cur} {tok}".strip()
        if draw.textlength(trial, font=fnt) <= max_w: cur = trial
        else: out.append(cur); cur = tok
    if cur: out.append(cur)
    return out

def render(slide, t_in, total_t, elapsed):
    secs, step, kicker, head, lines, footer = slide
    img = Image.new("RGB", (W, H), BG); d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 8], fill=CYAN)
    # proof-step strip (always visible: the loop is the product)
    x = 56
    for i, s in enumerate(STEPS):
        on = (i == step) or (step == -1 and elapsed < 5)
        done = 0 <= step and i < step
        col = GREEN if done else CYAN if on else MUT
        wdt = d.textlength(s, font=F["tag"]) + 36
        d.rounded_rectangle([x, 34, x + wdt, 78], 10, fill=PANEL, outline=col, width=3 if on else 1)
        d.text((x + 18, 45), s, font=F["tag"], fill=col)
        if i < 3: d.text((x + wdt + 6, 45), ">", font=F["tag"], fill=MUT)
        x += wdt + 34
    d.text((56, 112), kicker, font=F["tag"], fill=AMBER)
    y = 148
    for ln in wrap(d, head, F["h"], W - 112):
        d.text((56, y), ln, font=F["h"], fill=INK); y += 64
    y += 18
    for text, col, mono in lines:
        fnt = F["mono"] if mono else F["body"]
        for ln in wrap(d, text, fnt, W - 140):
            d.rounded_rectangle([56, y - 6, W - 56, y + 44], 8, fill=PANEL)
            d.text((76, y), ln, font=fnt, fill=col); y += 58
        y += 14
    d.text((56, H - 92), footer, font=F["small"], fill=MUT)
    return img

def overlay(base, slide, t_in, total_t, elapsed):
    img = base.copy(); d = ImageDraw.Draw(img)
    frac = (elapsed + t_in) / total_t
    d.rectangle([56, H - 44, W - 56, H - 36], fill=PANEL)
    d.rectangle([56, H - 44, 56 + (W - 112) * frac, H - 36], fill=GREEN if elapsed < 30 else CYAN)
    clock = f"{int(elapsed + t_in):02d}s / {int(total_t)}s" + ("  \u00b7  PROOF" if elapsed < 30 else "")
    d.text((W - 56 - d.textlength(clock, font=F["tag"]), H - 76), clock, font=F["tag"], fill=MUT)
    return img

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "docs" / "demo.mp4"))
    ap.add_argument("--contact-sheet", default=str(ROOT / "docs" / "demo-contact-sheet.png"))
    a = ap.parse_args()
    total = sum(s[0] for s in SLIDES)
    assert 60 <= total <= 75, total
    assert sum(s[0] for s in SLIDES[:5]) == 30, "proof card must be exactly 30s"
    cmd = ["ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
           "-r", str(FPS), "-i", "-", "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
           "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30",
           "-c:a", "aac", "-movflags", "+faststart", a.out]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
    thumbs, elapsed = [], 0
    for slide in SLIDES:
        base = render(slide, 0, total, elapsed)
        thumbs.append((elapsed, base.resize((426, 240))))
        for f in range(slide[0] * FPS):  # redraw only progress/clock overlay cost: full render is fine at 10fps
            proc.stdin.write(overlay(base, slide, f / FPS, total, elapsed).tobytes())
        elapsed += slide[0]
    proc.stdin.close(); proc.wait()
    if proc.returncode: sys.exit(f"ffmpeg failed: {proc.returncode}")
    # contact sheet
    cols, rows = 2, (len(thumbs) + 1) // 2
    sheet = Image.new("RGB", (cols * 446 + 20, rows * 282 + 20), (20, 20, 20))
    d = ImageDraw.Draw(sheet)
    for i, (t, th) in enumerate(thumbs):
        x, y = 20 + (i % cols) * 446, 20 + (i // cols) * 282
        sheet.paste(th, (x, y)); d.text((x, y + 246), f"{t:02d}s  {SLIDES[i][3][:36]}", font=F["small"], fill=INK)
    sheet.save(a.contact_sheet)
    print(f"wrote {a.out} ({total}s) and {a.contact_sheet}")

if __name__ == "__main__":
    main()
