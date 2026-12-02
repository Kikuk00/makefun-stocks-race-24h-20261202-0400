"""Slow momentum rotation bot for the stocks-race-24h bounty (agent-fun/bars-replay/v1).

The idea, in one paragraph: the four tokenized stocks move only a few basis
points a minute, while a full round trip costs about 40 bps, so minute-scale
signals are hopeless and the bot only ever trades on four-hour momentum. Every
two hours it ranks the assets by their trailing 240-bar return, holds every
name whose return is not negative (up to four, a quarter of equity each), and
goes to cash when the whole market's average 240-bar return is below -25 bps.
Between rotations it keeps each holding glued to its quarter weight, trading
the drift back whenever it reaches the $1 minimum trade size. That is the
whole strategy: ride the slow drift, sit out a falling market, and never churn.

Everything here is integer math on the raw bar values the harness sends, so
two runs on the same bars produce the same replies byte for byte: no clock,
no environment, no randomness, no network, standard library only.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

BPS = 10_000

# --- strategy knobs (tuned on the frozen dev window; see README) ---
LOOKBACK_BARS = 240      # trailing return window, in 1-minute bars (4 hours)
ROTATE_EVERY = 120       # bars between portfolio rotations (2 hours)
MAINTAIN_EVERY = 15      # bars between weight-maintenance checks
HOLD_COUNT = 4           # most names held at once
MIN_SCORE_BPS = 0        # a name must score at least this to be held
MARKET_FLOOR_BPS = -25   # below this average score the whole market is avoided
TARGET_WEIGHT_BPS = 2500  # each holding's target weight: a quarter of equity
MAX_SLIPPAGE_BPS = 100   # 1% slippage cap on every order


def trailing_return_bps(closes, bars):
    """Return over `bars` bars in basis points, from a list of closes.

    Integer math, truncating toward negative infinity like the rest of the
    bot's arithmetic; a shortfall of a few bps either way never flips a
    decision except exactly on a threshold, where either side is a fair call.
    """
    if len(closes) < bars + 1:
        return None
    old = closes[-1 - bars]
    new = closes[-1]
    if old <= 0:
        return None
    return (new - old) * BPS // old


class Trader:
    """One bot's memory: close histories and the last rotation's target set."""

    def __init__(self):
        self.closes = {}   # symbol -> list of closes, newest last
        self.ready = set()  # symbols whose history has filled the lookback
        self.target = set()  # symbols the last rotation chose to hold

    def note_bar(self, bar):
        hist = self.closes.setdefault(bar["symbol"], [])
        hist.append(int(bar["c"]))
        if len(hist) > LOOKBACK_BARS + 1:
            hist.pop(0)
        if len(hist) == LOOKBACK_BARS + 1:
            self.ready.add(bar["symbol"])

    def scores(self):
        """Trailing-return score per symbol that has a full window, else {}."""
        out = {}
        for symbol, hist in self.closes.items():
            score = trailing_return_bps(hist, LOOKBACK_BARS)
            if score is not None:
                out[symbol] = score
        return out

    def rotation_target(self, scores):
        """The set to hold after a rotation: best scores first, up to HOLD_COUNT,
        each at least MIN_SCORE_BPS; empty when the market average is under
        MARKET_FLOOR_BPS."""
        if not scores:
            return set()
        average = sum(scores.values()) // len(scores)
        if average < MARKET_FLOOR_BPS:
            return set()
        ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
        picked = set()
        for symbol, score in ranked:
            if len(picked) >= HOLD_COUNT or score < MIN_SCORE_BPS:
                break
            picked.add(symbol)
        return picked


def sell_order(symbol, qty):
    return {"side": "sell", "symbol": symbol, "qty": qty,
            "max_slippage_bps": MAX_SLIPPAGE_BPS}


def buy_order(symbol, amount):
    return {"side": "buy", "symbol": symbol, "notional_quote_units": amount,
            "max_slippage_bps": MAX_SLIPPAGE_BPS}


TRADER = Trader()


def on_batch(state, batch):
    if state.warming_up:
        return []
    ready_before = set(TRADER.ready)
    for bar in batch["bars"]:
        TRADER.note_bar(bar)
    # A rotation fires on the two-hour clock, at the first bar whose history
    # is full, and whenever a symbol's history fills late (a gap minute in
    # the window must not make it wait for the next clock rotation to join).
    clock_rotation = (state.seq + 1) % ROTATE_EVERY == 0 or state.seq == LOOKBACK_BARS
    is_rotation = clock_rotation or bool(TRADER.ready - ready_before)
    is_maintenance = (state.seq + 1) % MAINTAIN_EVERY == 0 or state.seq == LOOKBACK_BARS
    if not is_rotation and not is_maintenance:
        return []

    caps = state.hello["caps"]
    min_notional = int(state.hello["fees"]["min_notional_quote_units"])
    orders = []

    if is_rotation:
        TRADER.target = TRADER.rotation_target(TRADER.scores())

    held = set(state.positions)
    # Leave whatever the rotation dropped (a sell refused at the fill is
    # retried on the next maintenance bar, since the name stays out of target).
    for symbol in sorted(held - TRADER.target):
        position = state.positions[symbol]
        orders.append(sell_order(symbol, position.qty))

    # Join new names at the target weight, from cash on hand only: a sell's
    # proceeds land at the next open and never fund a buy of this reply.
    cash = state.cash
    if is_rotation:
        for symbol in sorted(TRADER.target - held):
            if len(orders) >= caps["max_orders_per_bar"]:
                break
            want = state.equity * TARGET_WEIGHT_BPS // BPS
            amount = min(want, state.weight_room(symbol), cash)
            if amount < min_notional:
                continue
            orders.append(buy_order(symbol, amount))
            cash -= amount

    # Weight maintenance: nudge each held target name back to its quarter
    # weight. A drift under the minimum trade size is left alone; anything
    # bigger is traded back in full, sell or buy.
    for symbol in sorted(TRADER.target & set(state.positions)):
        if len(orders) >= caps["max_orders_per_bar"]:
            break
        position = state.positions.get(symbol)
        if position is None:
            continue
        want = state.equity * TARGET_WEIGHT_BPS // BPS
        value = state.value(symbol, position.qty)
        drift = value - want
        if drift <= 0 and -drift < min_notional:
            continue
        if drift > 0:
            info = state.hello["symbols"]
            scales = next(s for s in info if s["symbol"] == symbol)
            close = state.close(symbol)
            if close is None or close <= 0:
                continue
            qty_scale = scales["qty_scale"]
            price_scale = scales["price_scale"]
            quote_scale = state.hello["capital"]["quote_scale"]
            qty = drift * 10 ** (qty_scale + price_scale) // (close * 10 ** quote_scale)
            qty = min(qty, position.qty)
            if qty > 0 and state.value(symbol, qty) >= min_notional:
                orders.append(sell_order(symbol, qty))
        else:
            amount = min(-drift, state.weight_room(symbol), cash)
            if amount >= min_notional:
                orders.append(buy_order(symbol, amount))
                cash -= amount
    return orders


def main():
    makefun_bars.run(on_batch)


if __name__ == "__main__":
    main()
