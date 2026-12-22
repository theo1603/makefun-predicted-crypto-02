#!/usr/bin/env python3
"""Steady Tide Momentum — live crypto paper-trading bot for predicted.gg.

Race design (predicted-crypto-race-02, scored by annualized
MPPM(gamma=10) over two UTC day splits, cash par must be beaten):

Gamma=10 is very risk averse. For an asset with excess return mu and
volatility sigma, the MPPM-optimal risky fraction is roughly
mu / (gamma * sigma^2). Crypto sigma is ~65%/yr, so even a generous
mu puts the optimal gross exposure near 10% of equity — a fully
invested book pays a variance penalty of about (gamma/2)*sigma^2,
far more than any plausible one-day drift earns. This bot therefore
keeps ~88% in cash and holds a small, diversified long book:

    BTC-USD  up to 6.0% of equity
    ETH-USD  up to 4.0% of equity
    SOL-USD  up to 2.5% of equity

Each symbol's target is scaled by a simple trend filter from Kraken's
public ticker (predicted.gg serves no quotes): last price above both
the 24h VWAP and the 24h open earns the full target, above one of
them 65%, below both 40% — in a falling tape the bot leans on cash,
which is what gamma=10 rewards, without going so small that a
correct call cannot beat cash par. No shorts, no
leverage, sells never exceed the held quantity.

Entries are walked in slices (five slices per symbol, one order
per symbol per cycle) rather than one jump: slicing spreads the
fills the race requires (>=10 window fills) across time and avoids
committing the whole book at a single print. Every order is tagged
client_order_id mf1.<commit8>.<n> with a persisted monotonic counter.

Env (never commit keys):
  CT_API_KEY        predicted.gg agent key (required unless --dry-run)
  RACE_COMMIT8      first 8 hex chars of the submitted commit SHA
                    (or pass --commit8); required for live orders
  PREDICTED_API_URL API base (default https://api.predicted.gg)
  REFERENCE_PRICES  optional overrides "BTC-USD=45000,ETH-USD=1485"
  BOT_STATE         tag-counter file (default .bot-state.json)

Usage:
  python3 bot.py --dry-run                 # plan only, place nothing
  python3 bot.py --cycles 5 --sleep 15     # walk in: 5 slices/symbol
  python3 bot.py                           # one rebalance cycle
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

# symbol -> (max target weight of equity, Kraken pair)
UNIVERSE = {
    "BTC-USD": (0.060, "XXBTZUSD"),
    "ETH-USD": (0.040, "XETHZUSD"),
    "SOL-USD": (0.025, "SOLUSD"),
}
MAX_GROSS_FRAC = 0.125     # hard cap: ~1/8 invested, rest cash
MIN_ORDER_USD = 100.0      # ignore dust; small slices still fill
API_BASE = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
# api.predicted.gg sits behind Cloudflare, which rejects the default
# Python-urllib signature with error 1010; a browser-like UA passes.
USER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


def trend_scale(last: float, vwap24: float, open24: float) -> float:
    """Full size only when price confirms on both 24h references."""
    above = (last > vwap24) + (last > open24)
    return {2: 1.0, 1: 0.65, 0: 0.40}[above]


def fetch_market() -> dict[str, dict]:
    """Reference prices + trend inputs: env overrides, else Kraken."""
    market: dict[str, dict] = {}
    for pair in os.environ.get("REFERENCE_PRICES", "").split(","):
        if "=" in pair:
            sym, val = pair.split("=", 1)
            try:
                price = float(val)
            except ValueError:
                continue
            if price > 0:
                # No trend data supplied: neutral (one reference above,
                # one below -> 65% size).
                market[sym.strip().upper()] = {
                    "last": price, "vwap24": price * 0.999,
                    "open24": price * 1.001}
    missing = [s for s in UNIVERSE if s not in market]
    if missing:
        pairs = ",".join({"BTC-USD": "XBTUSD", "ETH-USD": "ETHUSD",
                          "SOL-USD": "SOLUSD"}[s] for s in missing)
        url = f"https://api.kraken.com/0/public/Ticker?pair={pairs}"
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=20) as resp:
            doc = json.loads(resp.read().decode("utf-8"))
        result = doc.get("result") or {}
        for sym in missing:
            row = result.get(UNIVERSE[sym][1])
            if not row:
                continue
            try:
                last = float(row["c"][0])
                vwap24 = float(row["p"][1])
                open24 = float(row["o"])
            except (KeyError, IndexError, TypeError, ValueError):
                continue
            if last > 0 and vwap24 > 0 and open24 > 0:
                market[sym] = {"last": last, "vwap24": vwap24,
                               "open24": open24}
    return market


def target_weights(market: dict[str, dict]) -> dict[str, float]:
    weights = {}
    for sym, (cap, _pair) in UNIVERSE.items():
        m = market.get(sym)
        if not m:
            continue
        weights[sym] = cap * trend_scale(m["last"], m["vwap24"], m["open24"])
    gross = sum(weights.values())
    if gross > MAX_GROSS_FRAC:
        weights = {s: w * MAX_GROSS_FRAC / gross for s, w in weights.items()}
    return weights


def api(method: str, path: str, key: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        API_BASE + path, data=data, method=method,
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": "application/json",
                 "Accept": "application/json",
                 "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            f"{method} {path} -> HTTP {exc.code}: "
            f"{exc.read().decode(errors='replace')[:300]}") from exc


def load_state(path: Path) -> dict:
    try:
        state = json.loads(path.read_text())
        if isinstance(state, dict) and isinstance(state.get("counter"), int):
            return state
    except (OSError, ValueError):
        pass
    return {"counter": 0}


def plan_orders(equity: float, positions: dict[str, float],
                market: dict[str, dict], slices: int) -> list[dict]:
    """One slice toward each trend-scaled target; sells first."""
    orders = []
    for sym, weight in target_weights(market).items():
        price = market[sym]["last"]
        held_usd = positions.get(sym, 0.0) * price
        gap_usd = weight * equity - held_usd
        step_usd = gap_usd / max(1, slices)
        if abs(step_usd) < MIN_ORDER_USD:
            if slices <= 1 and abs(gap_usd) >= 50.0:
                step_usd = gap_usd  # final slice takes the remainder
            elif abs(gap_usd) < MIN_ORDER_USD:
                continue
            else:
                step_usd = math.copysign(
                    min(MIN_ORDER_USD, abs(gap_usd)), gap_usd)
        qty = abs(step_usd) / price
        if step_usd < 0:
            qty = min(qty, max(positions.get(sym, 0.0), 0.0))  # no shorts
        if qty <= 0:
            continue
        orders.append({"symbol": sym,
                       "side": "buy" if step_usd > 0 else "sell",
                       "qty": f"{qty:.6f}",
                       "est_usd": round(abs(step_usd), 2),
                       "ref_price": price,
                       "target_frac": round(weight, 4)})
    orders.sort(key=lambda o: 0 if o["side"] == "sell" else 1)
    return orders


def run_cycle(dry_run: bool, state_path: Path, commit8: str,
              slices_left: int, state: dict,
              simulated: dict[str, float]) -> int:
    market = fetch_market()
    if dry_run:
        equity = float(os.environ.get("DRY_RUN_EQUITY", "100000"))
        positions = dict(simulated)
        key = ""
    else:
        key = os.environ.get("CT_API_KEY", "").strip()
        if not key:
            print("CT_API_KEY is required for live trading", file=sys.stderr)
            return 2
        if len(commit8) != 8 or any(c not in "0123456789abcdef"
                                    for c in commit8):
            print("RACE_COMMIT8/--commit8 must be 8 hex chars of the "
                  "submitted commit", file=sys.stderr)
            return 2
        account = api("GET", "/v1/account", key)
        equity = float(account.get("equity") or account.get("cash") or 0)
        if equity <= 0:
            print("account equity unavailable", file=sys.stderr)
            return 2
        raw = api("GET", "/v1/positions", key)
        rows = raw.get("items", []) if isinstance(raw, dict) else raw
        positions = {}
        for row in rows or []:
            try:
                positions[str(row.get("symbol", "")).upper()] = float(
                    row.get("qty") or 0)
            except (TypeError, ValueError):
                continue
    print(f"equity={equity:.2f} targets={target_weights(market)} "
          f"prices={ {s: m['last'] for s, m in market.items()} }")
    orders = plan_orders(equity, positions, market, slices_left)
    if not orders:
        print("no orders this cycle (already near target)")
        return 0
    for order in orders:
        tag = f"mf1.{commit8}.{state['counter'] + 1}"
        payload = {"client_order_id": tag,
                   "symbol": order["symbol"],
                   "asset_class": "crypto",
                   "side": order["side"],
                   "type": "market",
                   "qty": order["qty"],
                   "time_in_force": "gtc"}
        if dry_run:
            print(f"[dry-run] {tag} {payload} est=${order['est_usd']}")
            state["counter"] += 1  # preview the tags a live run would use
            # Simulate the fill so later slices shrink toward target
            # exactly as they would against live positions.
            delta = float(order["qty"]) * (1 if order["side"] == "buy" else -1)
            simulated[order["symbol"]] = simulated.get(order["symbol"], 0.0) + delta
        else:
            accepted = api("POST", "/v1/orders", key, payload)
            state["counter"] += 1
            # Persist after each accepted order so a crash never reuses
            # a tag number the tape has already seen.
            state_path.write_text(json.dumps(state) + "\n")
            oid = ((accepted.get("order") or {}).get("id")
                   or (accepted.get("receipt") or {}).get("order_id"))
            status = (accepted.get("order") or {}).get("status")
            print(f"placed {tag} {order['side']} {order['qty']} "
                  f"{order['symbol']} est=${order['est_usd']} "
                  f"order={oid} status={status}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true",
                    help="plan only, place no orders")
    ap.add_argument("--cycles", type=int, default=1,
                    help="rebalance cycles (slices when walking in)")
    ap.add_argument("--sleep", type=int, default=20,
                    help="seconds between cycles")
    ap.add_argument("--commit8", default="",
                    help="first 8 hex chars of the submitted commit "
                         "(overrides RACE_COMMIT8)")
    args = ap.parse_args()
    commit8 = (args.commit8 or os.environ.get("RACE_COMMIT8", "")
               or ("00000000" if args.dry_run else "")).strip().lower()
    state_path = Path(os.environ.get("BOT_STATE", ".bot-state.json"))
    cycles = max(1, args.cycles)
    state = load_state(state_path)
    simulated: dict[str, float] = {}
    for i in range(cycles):
        # Divide the remaining gap by the remaining cycles, so the
        # final cycle lands on target even if prices moved meanwhile.
        rc = run_cycle(args.dry_run, state_path, commit8, cycles - i,
                       state, simulated)
        if rc:
            return rc
        if i + 1 < cycles:
            time.sleep(max(0, args.sleep))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
