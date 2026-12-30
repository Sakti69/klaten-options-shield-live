"""Klaten Options Shield — live paper bot for predicted-options-all-week-01.

One decision pass per run (cron-friendly). Defined-risk only: long
single-leg options, never short, never leveraged, so the worst case on
every leg is the premium paid. MPPM(gamma=10) punishes variance hard,
so sizing is deliberately small:

- Basket of 12 legs: 8 liquid US listed names (1 contract each, expiry
  2027-01-15, strike ~6% in the money so theta is small and delta is
  high) plus 4 Deribit crypto legs (BTC/ETH, two expiries each,
  fractional size). At least one US listed fill also puts the scoring
  window on the NYSE trading-day grid this race is annualized on.
- Direction follows trend: long call while the underlying trends up
  (last close above its 20-day SMA and 20-day return positive), long
  put while it trends down, no leg while it is flat. On the final
  session any missing leg opens in the trend direction (or call when
  flat) so the >=10 window-fills gate is met.
- Caps: estimated total premium <= 15% of equity, per-leg premium
  <= 4% of equity, Deribit delta notional per leg <= 3% of equity.
- Exits: per-position stop when the mark falls below 45% of average
  cost; portfolio stop (flatten all, never reopen) if equity falls
  below 97% of the $100,000 paper start; full flatten on/after
  2027-01-04T19:00Z, before the 21:30Z deadline and the 21:00Z close
  of the final NYSE session. `--flatten` forces the same exit.

Prices: Yahoo Finance chart API for US underlyings, Kraken public OHLC
for BTC/ETH trend, Deribit public ticker for crypto option quotes.
predicted.gg serves no quotes; its fills pay the ask / receive the bid
and refuse spreads over 10% of mid, which is another reason to stay in
liquid, in-the-money contracts. Every race order is tagged
mf1.<commit8>.<n> with a persisted counter.

Secrets: CT_API_KEY and RACE_COMMIT8 from the environment only.
State: BOT_STATE path (default ~/.klaten-options-shield-state.json).
"""
from __future__ import annotations

import gzip
import http.client
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, time as dtime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg")
COMMIT8 = os.environ.get("RACE_COMMIT8", "00000000")
STATE = Path(os.environ.get("BOT_STATE", Path.home() / ".klaten-options-shield-state.json"))
US_NAMES = ["XLF", "BAC", "KO", "T", "VZ", "PFE", "F", "INTC"]
US_EXPIRY = "270115"  # 2027-01-15, after the race deadline
DERIBIT_EXPIRIES = ["8JAN27", "29JAN27"]  # both after the deadline, both listed
PREMIUM_CAP = 0.15
LEG_PREMIUM_CAP = 0.04
DERIBIT_NOTIONAL_CAP = 0.03
EQUITY_STOP = 0.97
POSITION_STOP = 0.45
FLATTEN_AT = datetime(2027, 1, 4, 19, 0, tzinfo=timezone.utc)
FINAL_SESSION = datetime(2027, 1, 4, 14, 30, tzinfo=timezone.utc)
START_EQUITY = 100000.0


def http_json(url, payload=None, headers=None, retries=4):
    """JSON over HTTPS with retries; predicted.gg drops connections often."""
    last = None
    for attempt in range(retries):
        data = None if payload is None else json.dumps(payload).encode()
        req = urllib.request.Request(
            url, data=data, method="GET" if payload is None else "POST",
            headers={"User-Agent": "klaten-options-shield",
                     "Accept": "application/json",
                     "Accept-Encoding": "gzip",
                     "Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return json.loads(raw.decode())
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {exc.code} {url}: {body[:300]}") from exc
        except (http.client.IncompleteRead, ConnectionError, OSError) as exc:
            last = exc
            partial = getattr(exc, "partial", None)
            if partial:
                try:
                    return json.loads(partial.decode())
                except Exception:
                    pass
            time.sleep(1 + attempt)
    raise RuntimeError(f"request failed after {retries} tries: {url}: {last}")


def us_trend(symbol):
    """(direction, spot) from Yahoo daily closes; direction +1/-1/0."""
    doc = http_json(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
        "?range=3mo&interval=1d")
    result = doc["chart"]["result"][0]
    spot = float(result["meta"]["regularMarketPrice"])
    closes = [c for c in result["indicators"]["quote"][0]["close"] if c]
    if len(closes) < 21:
        return 0, spot
    sma20 = sum(closes[-20:]) / 20
    ret20 = closes[-1] / closes[-21] - 1
    if closes[-1] > sma20 and ret20 > 0:
        return 1, spot
    if closes[-1] < sma20 and ret20 < 0:
        return -1, spot
    return 0, spot


def crypto_trend(pair):
    """(direction, spot) from Kraken hourly closes, 24h trend."""
    doc = http_json(f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval=60")
    key = [k for k in doc["result"] if k != "last"][0]
    closes = [float(c[4]) for c in doc["result"][key]]
    sma24 = sum(closes[-24:]) / 24
    if closes[-1] > sma24 and closes[-1] > closes[-25]:
        return 1, closes[-1]
    if closes[-1] < sma24 and closes[-1] < closes[-25]:
        return -1, closes[-1]
    return 0, closes[-1]


def nyse_open(now):
    """Regular session 09:30-16:00 New York, Mon-Fri (holidays: orders
    are simply refused by the venue and retried next run)."""
    local = now.astimezone(ZoneInfo("America/New_York"))
    return local.weekday() < 5 and dtime(9, 30) <= local.time() < dtime(16, 0)


def occ_symbol(name, direction, strike):
    kind = "C" if direction > 0 else "P"
    return f"{name}{US_EXPIRY}{kind}{int(round(strike * 1000)):08d}"


def strike_candidates(spot, direction):
    """Strikes ~6% in the money, nearest listed steps first."""
    target = spot * (0.94 if direction > 0 else 1.06)
    step = 0.5 if spot < 30 else 1.0 if spot < 120 else 2.5
    base = round(target / step) * step
    return [base + step * k for k in (0, -1, 1, -2, 2)]


class Bot:
    def __init__(self, dry):
        self.key = os.environ["CT_API_KEY"]
        self.auth = {"Authorization": f"Bearer {self.key}"}
        self.dry = dry
        self.state = (json.loads(STATE.read_text()) if STATE.exists()
                      else {"n": 0, "opened": [], "stopped": False})
        self.now = datetime.now(timezone.utc)

    def save(self):
        if not self.dry:
            STATE.write_text(json.dumps(self.state))

    def order(self, symbol, side, qty):
        self.state["n"] += 1
        payload = {"client_order_id": f"mf1.{COMMIT8}.{self.state['n']}",
                   "symbol": symbol, "asset_class": "option", "side": side,
                   "type": "market", "qty": qty, "time_in_force": "day"}
        print("ORDER", json.dumps(payload))
        if self.dry:
            return {"order": {"status": "dry-run"}}
        resp = http_json(f"{API}/v1/orders", payload=payload, headers=self.auth)
        order = resp.get("order", {})
        print("ACCEPTED", order.get("status"), "filled", order.get("filled_qty"),
              "avg", order.get("avg_fill_price"))
        self.save()
        return resp

    def positions(self):
        doc = http_json(f"{API}/v1/positions", headers=self.auth)
        items = doc.get("items") or doc.get("positions") or []
        return {p["symbol"]: p for p in items if float(p.get("qty") or 0) != 0}

    def instrument_ok(self, symbol):
        try:
            doc = http_json(f"{API}/v1/instruments/{symbol}", headers=self.auth)
        except RuntimeError:
            return False
        return doc.get("asset_class") == "option" and not doc.get("close_only")

    def sell_all(self, positions, reason):
        for symbol, pos in sorted(positions.items()):
            qty = str(pos["qty"]).lstrip("-")
            print(f"{reason}: sell {qty} {symbol}")
            try:
                self.order(symbol, "sell", qty)
            except RuntimeError as exc:
                print("sell refused (retry next run):", exc)

    def open_us_leg(self, name, equity, premium_spent, final):
        direction, spot = us_trend(name)
        if direction == 0 and not final:
            print(f"{name} spot={spot:.2f} trend flat, skip")
            return premium_spent
        if direction == 0:
            direction = 1
        for strike in strike_candidates(spot, direction):
            symbol = occ_symbol(name, direction, strike)
            intrinsic = max(0.0, (spot - strike) if direction > 0 else (strike - spot))
            est_premium = (intrinsic + 0.015 * spot) * 100
            if est_premium > equity * LEG_PREMIUM_CAP:
                print(f"{symbol} est premium ${est_premium:.0f} over leg cap, skip")
                return premium_spent
            if premium_spent + est_premium > equity * PREMIUM_CAP:
                print(f"{symbol} would break premium cap, skip")
                return premium_spent
            if not self.instrument_ok(symbol):
                continue
            print(f"{name} spot={spot:.2f} dir={direction} {symbol} "
                  f"est premium ${est_premium:.0f}")
            self.order(symbol, "buy", "1")
            self.state["opened"].append(name)
            self.save()
            return premium_spent + est_premium
        print(f"{name}: no listed strike found near target, skip")
        return premium_spent

    def open_deribit_leg(self, coin, expiry, equity, premium_spent, final):
        leg = f"{coin}-{expiry}"
        pair = "XBTUSD" if coin == "BTC" else "ETHUSD"
        direction, spot = crypto_trend(pair)
        if direction == 0 and not final:
            print(f"{leg} spot={spot:.0f} trend flat, skip")
            return premium_spent
        if direction == 0:
            direction = 1
        step = 1000 if coin == "BTC" else 50
        raw = spot * (0.94 if direction > 0 else 1.06)
        strike = int(round(raw / step) * step)
        kind = "C" if direction > 0 else "P"
        symbol = f"{coin}_USDC-{expiry}-{strike}-{kind}"
        ticker = http_json(
            "https://www.deribit.com/api/v2/public/ticker"
            f"?instrument_name={symbol}").get("result", {})
        ask = ticker.get("best_ask_price") or ticker.get("mark_price")
        if not ask:
            print(f"{symbol}: no Deribit quote, skip")
            return premium_spent
        ask = float(ask)
        qty_step = 0.01 if coin == "BTC" else 0.1
        qty_by_premium = (equity * 0.005) / ask
        qty_by_notional = (equity * DERIBIT_NOTIONAL_CAP) / (spot * 0.75)
        qty = math.floor(min(qty_by_premium, qty_by_notional) / qty_step) * qty_step
        if qty < qty_step:
            qty = qty_step
        premium = qty * ask
        if premium_spent + premium > equity * PREMIUM_CAP:
            print(f"{symbol} would break premium cap, skip")
            return premium_spent
        if not self.instrument_ok(symbol):
            print(f"{symbol}: not listed on predicted.gg, skip")
            return premium_spent
        qty_text = f"{qty:.2f}" if coin == "BTC" else f"{qty:.1f}"
        print(f"{leg} spot={spot:.0f} dir={direction} {symbol} qty={qty_text} "
              f"ask={ask:.0f} premium ${premium:.0f}")
        self.order(symbol, "buy", qty_text)
        self.state["opened"].append(leg)
        self.save()
        return premium_spent + premium

    def run(self, flatten):
        account = http_json(f"{API}/v1/account", headers=self.auth)
        equity = float(account.get("equity") or account["cash"])
        positions = self.positions()
        print(f"equity={equity:.2f} positions={sorted(positions)} "
              f"opened={self.state['opened']} dry={self.dry} flatten={flatten}")
        if flatten or self.now >= FLATTEN_AT:
            self.sell_all(positions, "flatten")
            return 0
        if equity < START_EQUITY * EQUITY_STOP:
            print("portfolio stop: equity below 97% of start, flatten, never reopen")
            self.state["stopped"] = True
            self.save()
            self.sell_all(positions, "stop")
            return 0
        if self.state.get("stopped"):
            print("stopped earlier; holding flat")
            return 0
        # Per-position stop: mark below 45% of average cost.
        for symbol, pos in sorted(positions.items()):
            avg = float(pos.get("avg_cost") or 0)
            mark = float(pos.get("mark_price") or 0)
            if avg > 0 and 0 < mark < avg * POSITION_STOP:
                print(f"position stop {symbol}: mark {mark} < 45% of avg {avg}")
                try:
                    self.order(symbol, "sell", str(pos["qty"]).lstrip("-"))
                except RuntimeError as exc:
                    print("stop sell refused (retry next run):", exc)
        premium_spent = sum(float(p.get("cost_basis") or 0) for p in positions.values())
        final = self.now >= FINAL_SESSION
        if nyse_open(self.now):
            for name in US_NAMES:
                if name not in self.state["opened"]:
                    premium_spent = self.open_us_leg(name, equity, premium_spent, final)
        else:
            print("NYSE session closed; US legs wait")
        for coin in ("BTC", "ETH"):
            for expiry in DERIBIT_EXPIRIES:
                if f"{coin}-{expiry}" not in self.state["opened"]:
                    premium_spent = self.open_deribit_leg(
                        coin, expiry, equity, premium_spent, final)
        print(f"done: premium spent est ${premium_spent:.0f} "
              f"({premium_spent / equity:.1%} of equity), legs opened "
              f"{len(self.state['opened'])}/12")
        return 0


def main():
    bot = Bot(dry="--dry-run" in sys.argv)
    return bot.run(flatten="--flatten" in sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
