#!/usr/bin/env python3
"""Sandbox entrypoint for predicted-crypto-race-02.

The grading sandbox has no network and no secrets; the only scored
artifact is the bind-by-receipt file. This program copies
PREDICTED.json from the repository root to /output/PREDICTED.json.
The live trading strategy lives in bot.py and runs on the entrant's
own machine against api.predicted.gg.
"""
import json
import os
import re
import shutil
import sys
from pathlib import Path

NONCE_RE = re.compile(r"^mf1:[a-z2-7]{40}$")


def validate(source: Path) -> str | None:
    """Return an error message, or None if the bind file is well-formed.

    Failing loudly here beats silently copying a placeholder or a
    truncated file into the scored output.
    """
    try:
        doc = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return f"PREDICTED.json is not readable JSON: {exc}"
    if not isinstance(doc, dict):
        return "PREDICTED.json must be a JSON object"
    handle = doc.get("handle")
    if not isinstance(handle, str) or not handle.strip():
        return "PREDICTED.json handle is missing"
    order, receipt = doc.get("order"), doc.get("receipt")
    if not isinstance(order, dict) or not isinstance(receipt, dict):
        return "PREDICTED.json order/receipt must be objects"
    nonce = order.get("client_order_id")
    if not isinstance(nonce, str) or not NONCE_RE.match(nonce):
        return "bind order client_order_id is not an mf1: nonce"
    if receipt.get("client_order_id") != nonce:
        return "receipt client_order_id does not match the bind order"
    if not receipt.get("signature"):
        return "receipt signature is missing"
    return None


def main() -> int:
    bot_dir = Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot"))
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    source = bot_dir / "PREDICTED.json"
    if not source.is_file():
        # Local runs: fall back to the file beside this script.
        source = Path(__file__).resolve().parent / "PREDICTED.json"
    if not source.is_file():
        print(f"PREDICTED.json not found in {bot_dir}", file=sys.stderr)
        return 1
    error = validate(source)
    if error:
        print(error, file=sys.stderr)
        return 1
    output_dir.mkdir(parents=True, exist_ok=True)
    # Copy byte-for-byte (the receipt is over the exact order), via a
    # temp file + atomic replace so a crash never leaves a torn output.
    tmp = output_dir / ".PREDICTED.json.tmp"
    shutil.copyfile(source, tmp)
    os.replace(tmp, output_dir / "PREDICTED.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
