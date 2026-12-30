"""Bind-by-receipt helper for Klaten Options Shield.

Computes the deterministic mf1: bind nonce for this competition, the
make.fun account and the fresh predicted.gg agent, places one
far-below-touch resting limit buy on BTC-USD (qty 0.0001 at $1, GTC;
it never fills, so it adds no fill and no out-of-class record), and
writes PREDICTED.json with the handle, order and signed receipt.

Environment (never commit keys):
  CT_API_KEY              fresh agent's predicted.gg API key
  MAKEFUN_ACCOUNT_ID      make.fun account id
  PREDICTED_AGENT_ID      fresh agent id (agt_...)
  PREDICTED_AGENT_HANDLE  fresh agent handle
  PREDICTED_OUT           output path (default ./PREDICTED.json)
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg")
SLUG = "predicted-options-all-week-01"


def bind_nonce(account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{SLUG}\n{account_id}\n{agent_id}".encode()
    digest = hashlib.sha256(preimage).digest()
    return "mf1:" + base64.b32encode(digest).decode().rstrip("=").lower()[:40]


def main() -> int:
    key = os.environ["CT_API_KEY"]
    handle = os.environ["PREDICTED_AGENT_HANDLE"]
    nonce = bind_nonce(os.environ["MAKEFUN_ACCOUNT_ID"],
                       os.environ["PREDICTED_AGENT_ID"])
    payload = {"client_order_id": nonce, "symbol": "BTC-USD",
               "asset_class": "crypto", "side": "buy", "type": "limit",
               "qty": "0.0001", "limit_price": "1", "time_in_force": "gtc"}
    req = urllib.request.Request(
        f"{API}/v1/orders", data=json.dumps(payload).encode(), method="POST",
        headers={"User-Agent": "klaten-options-shield",
                 "Accept": "application/json", "Accept-Encoding": "gzip",
                 "Content-Type": "application/json",
                 "Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read()
        if resp.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
        accepted = json.loads(raw.decode())
    out = Path(os.environ.get("PREDICTED_OUT", "PREDICTED.json"))
    out.write_text(json.dumps(
        {"handle": handle, "order": accepted["order"],
         "receipt": accepted["receipt"]}, indent=2) + "\n")
    print(f"bind receipt for @{handle} nonce {nonce} written to {out}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
