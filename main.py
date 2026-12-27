"""Hourly Solana momentum rotation for the bars-replay/v1 harness.

Idea in one line: own the strongest few names only while their
trend edge is wide enough to pay the round-trip cost several
times over, and sit in cash when the whole board rolls over.

How a bar is decided
--------------------
* Every symbol gets a trend score: the gap between a 4-bar and a
  14-bar exponential average of closes, plus one quarter of the
  18-bar price change. The fast average reacts inside a day; the
  18-bar term stops a one-hour spike from looking like a trend.
* A name is buyable only above an 80 bps score floor (and above
  half its own hourly volatility). Fees plus slippage cost about
  30 bps round trip, so the floor asks for roughly 2.7x the cost
  in measured edge before capital moves.
* When the median score across the board is negative the floor
  doubles: in a falling tape most hourly breakouts are bounces,
  so only an exceptional name earns a position.
* At most four names are held, weighted by inverse volatility
  under the harness per-name cap, with 15% of the book left in
  cash as a fee and gap buffer. On the kit dev window this
  smaller book beat a 92% book on the shifted windows while
  giving up almost nothing on the headline window, so the
  calmer sizing is the one that ships.
* Positions leave on a negative score, a 4.5% loss from cost, or
  a profit lock (up 2.5% at the peak, then 3% off that peak).
  Small target gaps are ignored so churn cannot eat the edge.

The bot is deterministic: no randomness, no clock, no network.
It reads hello/batch lines on stdin and answers each batch with
one reply line carrying its orders.
"""

import json
import math
import sys

FAST_SPAN = 4
SLOW_SPAN = 14
MOMENTUM_BARS = 18
MOMENTUM_SHARE = 0.25
MAX_NAMES = 4
SCORE_FLOOR = 0.008
FALLING_BOARD_MULTIPLIER = 2.0
BOOK_EXPOSURE = 0.85
REBALANCE_GAP = 0.02
STOP_RATIO = 0.955
LOCK_PEAK_GAIN = 1.025
LOCK_PULLBACK = 0.97
SLIPPAGE_CAP_BPS = 80
VOLATILITY_WINDOW = 24
CASH_BUFFER = 0.01


def usable_price(raw):
    """Positive finite float for a raw bar field, else None."""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if value <= 0 or not math.isfinite(value):
        return None
    return value


class SymbolState:
    """Close history, both exponential averages, and peak close."""

    def __init__(self):
        self.closes = []
        self.fast = None
        self.slow = None
        self.peak_close = 0.0

    def record(self, close):
        self.closes.append(close)
        for span, field in ((FAST_SPAN, "fast"), (SLOW_SPAN, "slow")):
            current = getattr(self, field)
            if current is None:
                setattr(self, field, close)
            else:
                step = 2.0 / (span + 1)
                setattr(self, field, current + step * (close - current))

    def hourly_volatility(self):
        window = self.closes[-(VOLATILITY_WINDOW + 1):]
        if len(window) < 8:
            return 0.01
        moves = [math.log(window[i] / window[i - 1])
                 for i in range(1, len(window))]
        centre = sum(moves) / len(moves)
        variance = sum((m - centre) ** 2 for m in moves) / len(moves)
        return max(math.sqrt(variance), 0.001)

    def trend_score(self):
        if self.fast is None or self.slow is None:
            return None
        if len(self.closes) <= MOMENTUM_BARS or self.slow <= 0:
            return None
        ema_gap = self.fast / self.slow - 1.0
        drift = self.closes[-1] / self.closes[-1 - MOMENTUM_BARS] - 1.0
        return ema_gap + MOMENTUM_SHARE * drift


class MomentumBot:
    def __init__(self, hello):
        self.symbols = [entry["symbol"] for entry in hello["symbols"]]
        self.scales = {
            entry["symbol"]: (entry["price_scale"], entry["qty_scale"])
            for entry in hello["symbols"]
        }
        self.quote_scale = hello["capital"]["quote_scale"]
        self.warmup_bars = hello.get("warmup_bars", 0)
        self.weight_cap = hello["caps"]["max_weight_bps"] / 10000.0
        self.order_cap = hello["caps"]["max_orders_per_bar"]
        self.min_notional = int(hello["fees"]["min_notional_quote_units"])
        self.state = {symbol: SymbolState() for symbol in self.symbols}
        self.order_serial = 0

    def next_client_id(self):
        self.order_serial += 1
        return "m%d" % self.order_serial

    def position_value(self, symbol, qty, price):
        price_scale, qty_scale = self.scales[symbol]
        numerator = qty * price * (10 ** self.quote_scale)
        return numerator // (10 ** (price_scale + qty_scale))

    def pick_targets(self, scores):
        if not scores:
            return {}
        ordered_scores = sorted(scores.values())
        middle = ordered_scores[len(ordered_scores) // 2]
        floor = SCORE_FLOOR
        if middle < 0:
            floor *= FALLING_BOARD_MULTIPLIER
        ranked = sorted(scores, key=lambda s: scores[s], reverse=True)
        picked = []
        for symbol in ranked:
            hurdle = max(floor, 0.5 * self.state[symbol].hourly_volatility())
            if scores[symbol] > hurdle:
                picked.append(symbol)
            if len(picked) >= MAX_NAMES:
                break
        if not picked:
            return {}
        inverse_vol = {s: 1.0 / self.state[s].hourly_volatility()
                       for s in picked}
        total = sum(inverse_vol.values())
        return {
            s: min(self.weight_cap, BOOK_EXPOSURE * inverse_vol[s] / total)
            for s in picked
        }

    def decide(self, batch):
        fresh = {}
        for bar in batch.get("bars", []):
            symbol = bar.get("symbol")
            close = usable_price(bar.get("c"))
            if symbol in self.state and close is not None:
                fresh[symbol] = bar
                self.state[symbol].record(close)
        if batch["seq"] < self.warmup_bars:
            return []
        account = batch["account"]
        equity = int(account["equity_quote_units"])
        cash = int(account["cash_quote_units"])
        if equity <= 0:
            return []
        holdings = {p["symbol"]: p for p in account["positions"]
                    if int(p["qty"]) > 0}
        scores = {}
        for symbol in self.symbols:
            if symbol in fresh:
                score = self.state[symbol].trend_score()
                if score is not None:
                    scores[symbol] = score
        targets = self.pick_targets(scores)

        orders = []
        leaving = set()
        for symbol in sorted(holdings):
            position = holdings[symbol]
            qty = int(position["qty"])
            cost = int(position["cost_quote_units"])
            price = int(fresh[symbol]["c"]) if symbol in fresh else 0
            value = self.position_value(symbol, qty, price) if price else cost
            state = self.state[symbol]
            if price:
                state.peak_close = max(state.peak_close, float(price))
            gain = value / cost if cost else 1.0
            peak_gain = gain * state.peak_close / price if price else gain
            locked = (peak_gain >= LOCK_PEAK_GAIN
                      and gain <= peak_gain * LOCK_PULLBACK)
            wanted = targets.get(symbol, 0.0) * equity
            if symbol not in targets or gain <= STOP_RATIO or locked \
                    or scores.get(symbol, 0.0) < 0:
                sell_qty = qty
            elif value - wanted > REBALANCE_GAP * equity:
                sell_qty = qty * int(value - wanted) // max(value, 1)
            else:
                continue
            sell_qty = max(0, min(sell_qty, qty))
            if sell_qty > 0 and len(orders) < self.order_cap:
                orders.append({
                    "side": "sell",
                    "client_id": self.next_client_id(),
                    "symbol": symbol,
                    "qty": str(sell_qty),
                    "max_slippage_bps": SLIPPAGE_CAP_BPS,
                })
                if sell_qty == qty:
                    state.peak_close = 0.0
                    leaving.add(symbol)

        spendable = max(0, cash - int(CASH_BUFFER * equity))
        committed = 0
        for symbol in sorted(targets, key=lambda s: -targets[s]):
            if symbol in leaving or len(orders) >= self.order_cap:
                continue
            current = 0
            if symbol in holdings and symbol in fresh:
                current = self.position_value(
                    symbol, int(holdings[symbol]["qty"]),
                    int(fresh[symbol]["c"]))
            gap = int(targets[symbol] * equity) - current
            notional = min(gap, spendable - committed)
            if gap > REBALANCE_GAP * equity and notional >= max(
                    self.min_notional, equity // 200):
                orders.append({
                    "side": "buy",
                    "client_id": self.next_client_id(),
                    "symbol": symbol,
                    "notional_quote_units": str(notional),
                    "max_slippage_bps": SLIPPAGE_CAP_BPS,
                })
                committed += notional
        return orders


def run(stream_in, stream_out):
    bot = None
    for raw_line in stream_in:
        line = raw_line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if not isinstance(message, dict):
            continue
        kind = message.get("type")
        if kind == "hello":
            bot = MomentumBot(message)
        elif kind == "batch" and bot is not None:
            reply = {"type": "reply", "seq": message["seq"],
                     "orders": bot.decide(message)}
            stream_out.write(json.dumps(reply, separators=(",", ":")) + "\n")
            stream_out.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    run(sys.stdin, sys.stdout)
