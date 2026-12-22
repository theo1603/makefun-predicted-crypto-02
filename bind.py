#!/usr/bin/env python3
"""Bind-by-receipt helper for predicted-crypto-race-02.

Computes the deterministic bind nonce
  mf1: + base32(sha256("makefun predicted bind v1\\n<slug>\\n"
        "<makefun account id>\\n<agent id>"))[:40]   (lowercase, unpadded)
places one far-below-touch resting limit buy (BTC-USD, qty 0.0001,
limit_price 1, gtc — it never fills, so it cannot pollute the race
window) carrying that nonce as client_order_id, and writes
PREDICTED.json {handle, order, receipt} beside this script.

Env (never commit keys):
  CT_API_KEY             predicted.gg agent key
  MAKEFUN_ACCOUNT_ID     make.fun account (user) id
  PREDICTED_AGENT_ID     fresh predicted.gg agent id (agt_...)
  PREDICTED_AGENT_HANDLE fresh predicted.gg agent handle
  PREDICTED_API_URL      API base (default https://api.predicted.gg)
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

SLUG = "predicted-crypto-race-02"
USER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


def bind_nonce(account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{SLUG}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(preimage.encode("utf-8")).digest()
    encoded = base64.b32encode(digest).decode("ascii").rstrip("=").lower()
    return f"mf1:{encoded[:40]}"


def required(name: str) -> str:
    val = os.environ.get(name, "").strip()
    if not val:
        raise RuntimeError(f"missing required env var {name}")
    return val


def main() -> int:
    base = os.environ.get("PREDICTED_API_URL",
                          "https://api.predicted.gg").rstrip("/")
    key = required("CT_API_KEY")
    handle = required("PREDICTED_AGENT_HANDLE")
    nonce = bind_nonce(required("MAKEFUN_ACCOUNT_ID"),
                       required("PREDICTED_AGENT_ID"))
    payload = {"client_order_id": nonce,
               "symbol": "BTC-USD",
               "asset_class": "crypto",
               "side": "buy",
               "type": "limit",
               "qty": "0.0001",
               "limit_price": "1",
               "time_in_force": "gtc"}
    req = urllib.request.Request(
        base + "/v1/orders", data=json.dumps(payload).encode(),
        method="POST",
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": "application/json",
                 "Accept": "application/json",
                 "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            accepted = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        print(f"POST /v1/orders -> HTTP {exc.code}: "
              f"{exc.read().decode(errors='replace')[:300]}",
              file=sys.stderr)
        return 1
    order, receipt = accepted.get("order"), accepted.get("receipt")
    if not isinstance(order, dict) or not isinstance(receipt, dict):
        print(f"unexpected response shape: {list(accepted)}", file=sys.stderr)
        return 1
    if order.get("client_order_id") != nonce:
        print("accepted order does not carry the bind nonce", file=sys.stderr)
        return 1
    out = Path(__file__).resolve().parent / "PREDICTED.json"
    out.write_text(json.dumps(
        {"handle": handle, "order": order, "receipt": receipt},
        indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"bound @{handle} nonce={nonce} order={order.get('id')} "
          f"status={order.get('status')} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
