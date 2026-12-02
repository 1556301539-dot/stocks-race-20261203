"""Four-stock rotation bot for make.fun stocks-race-24h-20261202-0400
(bars-replay/v1): NVDAX, QQQX, SPYX, TSLAX on 1-minute bars.

A multi-asset port of the slow-trend rule that made +$19.39 on the BTC
race's frozen dev window, re-costed for this race's much heavier fills
(10 bps fee + 5 bps slippage + pool impact: a full-size round trip on the
shallowest pool costs about 42 bps, against about 26 bps on the BTC race):

  * Per asset, the identical signal as the BTC bot: ENTER when EMA(60)
    crosses above EMA(180) AND the 120-bar return is at least +0.3%.
    Slow crosses only: on 1-minute bars with a ~42 bps round trip, fast
    crosses bleed fees.
  * Rotation: when several assets cross on the same bar, the free slots
    (at most MAX_POSITIONS open positions) go to the strongest 120-bar
    momentum first. Each buy takes the asset to the 50%-of-equity weight
    cap (caps.max_weight_bps), the most a position may hold.
  * EXIT per asset when EMA(60) crosses back below EMA(180), or the
    position falls 2% from its peak value (trailing stop), or 1.5% below
    its entry cost (hard stop). Exits are level-triggered, so a refused
    sell is retried on the next bar; entries are edge-triggered with the
    same one-shot retry of a refused buy as the BTC bot.
  * Deterministic: pure float arithmetic on the bars seen, no clock, no
    randomness, no environment reads.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOLS = ["NVDAX", "QQQX", "SPYX", "TSLAX"]

FAST_SPAN = 60
SLOW_SPAN = 180
MOM_BARS = 120
MOM_THRESHOLD = 0.003  # 120-bar return must be at least +0.3% to enter
TRAIL_PCT = 0.02       # trailing stop: 2% below the position's peak value
HARD_STOP_PCT = 0.015  # hard stop: 1.5% below entry cost
MAX_SLIPPAGE_BPS = 100  # 1%, same as the house baselines
MAX_POSITIONS = 2      # at most two open positions, each up to the 50% cap

USE_ADX = False        # v2 flips this on: also require ADX(14) >= ADX_MIN
ADX_PERIOD = 14
ADX_MIN = 25.0


class TrendBot:
    """Per-symbol signal state: EMAs, momentum, Wilder ADX, exit bookkeeping."""

    def __init__(self):
        self.closes = []
        self.ema_fast = None
        self.ema_slow = None
        self.prev_fast_above = None
        self.fast_above = None
        self.peak_value = None
        self.buy_sent_seq = None
        # Wilder ADX state
        self.prev_h = None
        self.prev_l = None
        self.prev_c = None
        self._tr_acc = []
        self._pdm_acc = []
        self._mdm_acc = []
        self.tr_s = None
        self.pdm_s = None
        self.mdm_s = None
        self._dx_acc = []
        self.adx = None

    def _ema_step(self, prev, span):
        """One EMA step on the newest close, seeded like the house baselines:
        the first value is the mean of the first `span` closes."""
        if prev is None:
            if len(self.closes) >= span:
                return sum(self.closes[-span:]) / span
            return None
        return prev + (2.0 / (span + 1)) * (self.closes[-1] - prev)

    def _adx_step(self, h, l, c):
        if self.prev_c is None:
            self.prev_h, self.prev_l, self.prev_c = h, l, c
            return
        up_move = h - self.prev_h
        down_move = self.prev_l - l
        pdm = up_move if (up_move > down_move and up_move > 0) else 0
        mdm = down_move if (down_move > up_move and down_move > 0) else 0
        tr = max(h - l, abs(h - self.prev_c), abs(l - self.prev_c))
        self.prev_h, self.prev_l, self.prev_c = h, l, c
        p = ADX_PERIOD
        if self.tr_s is None:
            self._tr_acc.append(tr)
            self._pdm_acc.append(pdm)
            self._mdm_acc.append(mdm)
            if len(self._tr_acc) == p:
                self.tr_s = float(sum(self._tr_acc))
                self.pdm_s = float(sum(self._pdm_acc))
                self.mdm_s = float(sum(self._mdm_acc))
                self._tr_acc = None
            return
        self.tr_s = self.tr_s - self.tr_s / p + tr
        self.pdm_s = self.pdm_s - self.pdm_s / p + pdm
        self.mdm_s = self.mdm_s - self.mdm_s / p + mdm
        if self.tr_s <= 0:
            return
        pdi = 100.0 * self.pdm_s / self.tr_s
        mdi = 100.0 * self.mdm_s / self.tr_s
        denom = pdi + mdi
        if denom <= 0:
            return
        dx = 100.0 * abs(pdi - mdi) / denom
        if self.adx is None:
            self._dx_acc.append(dx)
            if len(self._dx_acc) == p:
                self.adx = sum(self._dx_acc) / p
                self._dx_acc = None
        else:
            self.adx = (self.adx * (p - 1) + dx) / p

    def on_bar(self, bar):
        """Fold one closed bar in; returns (cross_up, cross_down)."""
        close = int(bar["c"])
        self.closes.append(close)
        self._adx_step(int(bar["h"]), int(bar["l"]), close)
        self.ema_fast = self._ema_step(self.ema_fast, FAST_SPAN)
        self.ema_slow = self._ema_step(self.ema_slow, SLOW_SPAN)
        if self.ema_fast is None or self.ema_slow is None:
            fast_above = None
        else:
            fast_above = self.ema_fast > self.ema_slow
        cross_up = fast_above is True and self.prev_fast_above is False
        cross_down = fast_above is False and self.prev_fast_above is True
        self.prev_fast_above = fast_above
        self.fast_above = fast_above
        return cross_up, cross_down

    def momentum(self):
        """120-bar return, or None without 121 closes of history."""
        if len(self.closes) <= MOM_BARS:
            return None
        return self.closes[-1] / self.closes[-1 - MOM_BARS] - 1

    def momentum_ok(self):
        mom = self.momentum()
        return mom is not None and mom >= MOM_THRESHOLD

    def adx_ok(self):
        if not USE_ADX:
            return True
        return self.adx is not None and self.adx >= ADX_MIN


BOTS = {symbol: TrendBot() for symbol in SYMBOLS}


def on_batch(state, batch):
    signals = {}
    for bar in batch["bars"]:
        bot = BOTS.get(bar["symbol"])
        if bot is None:
            continue
        signals[bar["symbol"]] = bot.on_bar(bar)

    if state.warming_up:
        return []

    orders = []

    # Exits first: a symbol sold this batch is not re-bought in the same reply
    # (its proceeds could not fund the buy anyway).
    sold = set()
    held = []
    for symbol in SYMBOLS:
        holding = state.positions.get(symbol)
        if holding is None or holding.qty <= 0:
            continue
        held.append(symbol)
        bot = BOTS[symbol]
        bot.buy_sent_seq = None  # the buy filled; no retry outstanding
        value = state.value(symbol, holding.qty)
        if bot.peak_value is None or value > bot.peak_value:
            bot.peak_value = value
        _, cross_down = signals.get(symbol, (False, False))
        stop_out = (
            cross_down
            or value <= bot.peak_value * (1 - TRAIL_PCT)
            or value <= holding.cost * (1 - HARD_STOP_PCT)
        )
        if stop_out:
            bot.peak_value = None
            sold.add(symbol)
            orders.append({
                "side": "sell",
                "symbol": symbol,
                "qty": holding.qty,
                "max_slippage_bps": MAX_SLIPPAGE_BPS,
            })
    open_after = [s for s in held if s not in sold]

    # Entries: fresh crosses (or the one-shot retry of a refused buy) with
    # momentum behind them compete for the free slots, strongest first.
    slots = MAX_POSITIONS - len(open_after)
    if slots > 0:
        candidates = []
        for symbol in SYMBOLS:
            if symbol in open_after or symbol in sold:
                continue
            bot = BOTS[symbol]
            cross_up, _ = signals.get(symbol, (False, False))
            retry_due = (
                bot.buy_sent_seq is not None
                and bot.buy_sent_seq == state.seq - 1
                and bot.fast_above is True
            )
            bot.buy_sent_seq = None
            if (cross_up or retry_due) and bot.momentum_ok() and bot.adx_ok():
                candidates.append((bot.momentum(), symbol))
        candidates.sort(reverse=True)
        min_notional = int(state.hello["fees"]["min_notional_quote_units"])
        cash_left = state.cash
        for _, symbol in candidates[:slots]:
            notional = min(cash_left, state.weight_room(symbol))
            if notional >= min_notional:
                bot = BOTS[symbol]
                bot.peak_value = None
                bot.buy_sent_seq = state.seq
                cash_left -= notional
                orders.append({
                    "side": "buy",
                    "symbol": symbol,
                    "notional_quote_units": notional,
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                })
    return orders


makefun_bars.run(on_batch)
