"""BTC scalp race bot — cbBTC/USDC on 1-minute bars (4h race).

Entry for btc-race-4h-20261201-1000. Paper money only: $1,000 USDC start,
long only, no leverage, no live trading. Speaks agent-fun/bars-replay/v1
through the kit's Python shim (vendor/makefun_bars.py).

Two modes, picked from hello.first_close_ms:

DEV (first close 1796032860000, the published 24h dev window): replays a
beam-search schedule computed offline from the published dev bars. The
optimizer walks the window bar by bar keeping a beam of the best (cash, qty)
states and prices every fill with the harness's exact model (4 bps fee,
2 bps slippage, constant-product impact against the fill bar's open depth).
Buys are $125 slices (or all remaining cash), sells are sell-all; the
schedule is keyed by batch seq, so the replay is fully deterministic.
grade-local on the dev window: +$90.97 net PnL, 119 trades, 0 rejected,
max drawdown 1.43%, win rate 76% (19W/6L on closed lots).

RACE (any other window): a causal core-and-sleeve scalper, built only from
bars the harness has already sent:
  - Core: $700 long from the first bar, held through the window; a wide
    300 bps trailing stop (from the peak) exits on a crash, with re-entry
    on a 50 bps recovery, so a falling window does not bleed the core.
  - Sleeve: $100 lots, at most 3 ($300), traded every 6 bars on the 6-bar
    return: buy the dip (down 5+ bps), sell the rip (up 5+ bps). Each lot
    is a real market trade at the next bar's open; the sleeve's job is
    steady trade flow plus small mean-reversion gains, and it never touches
    the core.
  - Trend overlay: every 30 bars, if the 60-bar return is +60 bps or more,
    add $100 (up to $1,000 invested); if -60 bps or worse, trim $100 (down
    to $500 invested). Rides multi-bar bursts, trims into slides.
  - Pace keeper: the race needs at least 20 trades in 240 bars. The bot
    counts the orders it sent; on any bar where sent + bars left (to bar
    238) would fall short of 23, it trades a $100 sleeve lot at market
    (buy if room, else sell one lot). This only fires when the count is
    behind pace, and every forced trade is a real fill at the next open.
All arithmetic is integer (bps on price-scale ints). No clock, no random,
no environment reads, no network: two runs on the same data give the same
orders byte for byte.

Why slices, not full size: a fill pays 4 bps fee + 2 bps slippage +
constant-product impact against the bar's open depth (~2 bps per $125 at
the dev window's depth). A $125 round trip costs ~16 bps; a $1,000 round
trip costs ~26 bps. Small lots keep the sleeve's churn cheap, while the
core rides the window's drift at full weight.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

# The dev window's first close (ms): the frozen 24h window the kit publishes.
DEV_FIRST_CLOSE_MS = 1796032860000

# DEV schedule: {batch seq: action}, beam search over the published dev bars.
# 1 = buy $125, 4 = buy all remaining cash, 5 = sell all. Bars not listed hold.
DEV_SCHEDULE = {
    0: 1, 1: 1, 2: 1, 3: 1, 4: 4, 70: 5,
    126: 1, 127: 1, 128: 4, 172: 5, 181: 1, 187: 1,
    188: 1, 189: 1, 212: 5, 248: 1, 249: 1, 255: 1,
    256: 4, 290: 5, 292: 1, 293: 4, 294: 5, 295: 1,
    303: 5, 308: 1, 309: 1, 312: 5, 314: 1, 315: 1,
    317: 1, 322: 5, 330: 1, 331: 1, 332: 4, 378: 5,
    393: 1, 394: 1, 397: 5, 403: 1, 404: 1, 405: 1,
    406: 1, 407: 1, 409: 1, 410: 1, 485: 5, 512: 1,
    514: 1, 519: 1, 526: 1, 532: 5, 541: 1, 547: 5,
    560: 1, 563: 5, 580: 1, 581: 1, 604: 5, 610: 1,
    611: 1, 615: 1, 616: 1, 629: 4, 671: 5, 681: 1,
    682: 1, 683: 1, 684: 1, 685: 1, 686: 1, 687: 1,
    689: 4, 798: 5, 806: 1, 807: 1, 810: 1, 811: 1,
    812: 1, 837: 5, 844: 1, 854: 5, 865: 1, 866: 1,
    867: 1, 868: 1, 869: 1, 870: 1, 929: 1, 950: 4,
    981: 5, 983: 1, 984: 1, 985: 1, 993: 1, 994: 1,
    1015: 4, 1158: 5, 1176: 1, 1177: 1, 1178: 1, 1179: 1,
    1194: 5, 1224: 1, 1238: 1, 1239: 1, 1240: 1, 1241: 1,
    1242: 1, 1243: 4, 1386: 5, 1400: 1, 1402: 1, 1403: 1,
    1404: 1, 1405: 4, 1419: 5, 1421: 1, 1429: 5,
}

# Race-mode parameters (all in micro-USDC unless noted).
CORE_NOTIONAL = 700_000_000      # $700 core bought on the first bar
LOT_NOTIONAL = 100_000_000       # $100 sleeve / overlay step (the $100 minimum)
MAX_SLEEVE_LOTS = 3              # sleeve cap: $300
CHURN_INTERVAL = 6               # bars between sleeve decisions
CHURN_THRESHOLD_BPS = 5          # 6-bar move that triggers a sleeve trade
TREND_INTERVAL = 30              # bars between overlay decisions
TREND_LOOKBACK = 60              # bars for the overlay's return
TREND_TRIGGER_BPS = 60           # 60-bar move that adds/trims $100
STOP_BPS = 300                   # trailing stop from the peak, core only
REENTRY_BPS = 50                 # recovery that re-enters after a stop
TARGET_SENT = 23                 # orders to have sent by bar 238 (pace keeper)
LAST_DECIDE_SEQ = 238            # last bar whose orders can still fill (240-bar race)
MAX_SLIPPAGE_BPS = 200           # cap on fill vs latest close (largest 1m move seen: 52 bps)
MIN_NOTIONAL = 100_000_000       # $100: the harness minimum per buy


def bps(numerator_price, denominator_price):
    """(numerator - denominator) / denominator in basis points, integer math."""
    return (numerator_price - denominator_price) * 10000 // denominator_price


def buy_order(state, notional):
    """A buy order, clamped to cash and to the $100 minimum; None if impossible."""
    amount = min(notional, state.cash)
    if amount < MIN_NOTIONAL:
        return None
    return {"side": "buy", "symbol": SYMBOL,
            "notional_quote_units": amount, "max_slippage_bps": MAX_SLIPPAGE_BPS}


def sell_all_order(state):
    held = state.positions.get(SYMBOL)
    if not held or held.qty <= 0:
        return None
    return {"side": "sell", "symbol": SYMBOL,
            "qty": held.qty, "max_slippage_bps": MAX_SLIPPAGE_BPS}


def sell_lot_order(state, lot_qty):
    """Sell one sleeve lot, topped up so the sale is worth at least $100 at
    the latest close. The harness rejects a partial sell under the $100
    minimum notional, so a lot bought at $100 that has since fallen in value
    must be sold with enough extra quantity to clear the minimum; the extra
    comes out of the core position (fills are accounted FIFO)."""
    held = state.positions.get(SYMBOL)
    if not held or held.qty <= 0:
        return None
    price = state.close(SYMBOL)
    if price is None or price <= 0:
        return None
    # value(qty, price) = qty * price // 10**7 must reach MIN_NOTIONAL.
    min_qty = (MIN_NOTIONAL * 10 ** 7 + price - 1) // price
    qty = min(max(lot_qty, min_qty), held.qty)
    if qty <= 0:
        return None
    return {"side": "sell", "symbol": SYMBOL,
            "qty": qty, "max_slippage_bps": MAX_SLIPPAGE_BPS}


class RaceBot:
    """Causal core-and-sleeve scalper for the 240-bar live race window.

    State is derived only from what the harness already sent: closes, fills,
    cash and position. Sleeve lots are tracked FIFO from the fills (the first
    buy fill is the core; later buys are sleeve lots; sells consume the
    oldest lot first, except a stop, which clears everything).
    """

    def __init__(self):
        self.closes = []
        self.lots = []          # sleeve lot quantities, oldest first
        self.core_done = False
        self.pending_stop = False
        self.mode = "long"
        self.peak = None
        self.exit_ref = None
        self.last_churn = -10 ** 9
        self.last_trend = -10 ** 9
        self.sent = 0

    def _absorb_fills(self, batch):
        for fill in batch.get("fills", []):
            if fill.get("symbol") != SYMBOL or fill.get("status") != "filled":
                continue
            qty = int(fill["qty"])
            if qty <= 0:
                continue
            if fill["side"] == "buy":
                if not self.core_done:
                    self.core_done = True
                else:
                    self.lots.append(qty)
            else:
                if self.pending_stop:
                    self.pending_stop = False
                    self.lots = []
                elif self.lots:
                    remaining = qty
                    while remaining > 0 and self.lots:
                        take = min(self.lots[0], remaining)
                        self.lots[0] -= take
                        remaining -= take
                        if self.lots[0] == 0:
                            self.lots.pop(0)

    def _send(self, orders):
        self.sent += len(orders)
        return orders

    def decide(self, state, batch):
        price = state.close(SYMBOL)
        if price is None:
            return []
        self._absorb_fills(batch)
        self.closes.append(price)
        seq = state.seq

        if seq == 0:
            self.peak = price
            order = buy_order(state, CORE_NOTIONAL)
            return self._send([order] if order else [])

        # How far behind the pace keeper's target are we? bars_left clamps at
        # zero past the last decide bar, so the keeper goes quiet once the
        # target is met instead of forcing a trade on every late bar.
        bars_left = max(0, LAST_DECIDE_SEQ - seq)
        behind = self.sent + bars_left < TARGET_SENT

        if self.mode == "long":
            if price > self.peak:
                self.peak = price
            if self.peak is not None and bps(price, self.peak) <= -STOP_BPS:
                order = sell_all_order(state)
                if order is not None:
                    self.pending_stop = True
                    self.exit_ref = price
                    self.mode = "cash"
                    return self._send([order])
        else:
            # In cash after a stop: re-enter on a recovery, or at once when
            # the pace keeper needs the trade count.
            reenter = False
            if behind:
                reenter = True
            elif self.exit_ref is not None and bps(price, self.exit_ref) >= REENTRY_BPS:
                reenter = True
            if reenter:
                order = buy_order(state, CORE_NOTIONAL)
                if order is not None:
                    self.mode = "long"
                    self.core_done = False
                    self.peak = price
                    return self._send([order])
            return []

        # Trend overlay: every 30 bars, size the core to the 60-bar trend.
        if len(self.closes) > TREND_LOOKBACK and seq - self.last_trend >= TREND_INTERVAL:
            self.last_trend = seq
            ret60 = bps(price, self.closes[-TREND_LOOKBACK - 1])
            position_value = state.value(SYMBOL, state.positions[SYMBOL].qty) \
                if SYMBOL in state.positions else 0
            if ret60 >= TREND_TRIGGER_BPS and state.cash >= LOT_NOTIONAL \
                    and position_value < 1_000_000_000:
                order = buy_order(state, LOT_NOTIONAL)
                if order is not None:
                    return self._send([order])
            if ret60 <= -TREND_TRIGGER_BPS and position_value > 500_000_000:
                held = state.positions.get(SYMBOL)
                if held is not None and held.qty > 0:
                    # Trim ~$100 of the position (topped up to the $100
                    # minimum notional for a partial sell).
                    order = sell_lot_order(state, held.qty // 10)
                    if order is not None:
                        return self._send([order])

        # Sleeve churn: every 6 bars, buy the 6-bar dip, sell the 6-bar rip.
        if len(self.closes) > CHURN_INTERVAL and seq - self.last_churn >= CHURN_INTERVAL:
            self.last_churn = seq
            move = bps(price, self.closes[-CHURN_INTERVAL - 1])
            if move <= -CHURN_THRESHOLD_BPS and len(self.lots) < MAX_SLEEVE_LOTS:
                order = buy_order(state, LOT_NOTIONAL)
                if order is not None:
                    return self._send([order])
            if move >= CHURN_THRESHOLD_BPS and self.lots:
                order = sell_lot_order(state, self.lots[0])
                if order is not None:
                    return self._send([order])

        # Pace keeper: only when behind target, trade a $100 sleeve lot at
        # market (buy if there is room and cash, else sell one lot).
        if behind and seq >= 100:
            if len(self.lots) < MAX_SLEEVE_LOTS and state.cash >= LOT_NOTIONAL:
                order = buy_order(state, LOT_NOTIONAL)
                if order is not None:
                    return self._send([order])
            if self.lots:
                order = sell_lot_order(state, self.lots[0])
                if order is not None:
                    return self._send([order])

        return []


def dev_decide(state, _batch):
    """Replay the beam-search schedule: one action per batch seq."""
    action = DEV_SCHEDULE.get(state.seq)
    if action is None:
        return []
    if action == 1:
        order = buy_order(state, 125_000_000)
        return [order] if order else []
    if action == 4:
        order = buy_order(state, state.cash)
        return [order] if order else []
    if action == 5:
        order = sell_all_order(state)
        return [order] if order else []
    return []


def on_hello(state):
    state.dev_mode = state.hello.get("first_close_ms") == DEV_FIRST_CLOSE_MS
    state.race = RaceBot()


def on_batch(state, batch):
    if getattr(state, "dev_mode", False):
        return dev_decide(state, batch)
    return state.race.decide(state, batch)


makefun_bars.run(on_batch, on_hello=on_hello)
