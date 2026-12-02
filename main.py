"""Tide Rider: a trend-following bot for tokenized US stocks (agent-fun/bars-replay/v1).

Strategy, in plain words: ride multi-hour trends and cut losers fast.
For each of NVDAX, QQQX, SPYX and TSLAX the bot watches the 60-minute return
of the close. When a stock has risen more than 60 bps in the last hour and its
close sits above its 60-bar exponential average, the bot buys about a quarter
of equity (scaled up for calm stocks, down for jumpy ones, never more than
40% of equity in one name). While holding, it sells everything when the
60-minute return turns below -40 bps, when the gain tops +300 bps, when the
loss passes -250 bps, when the price trails 120 bps off its peak since entry,
or after 360 bars. Winners get one or two half-size top-ups while the
momentum is still confirming and the position is in profit. No shorts, no
leverage, at most 16 orders a reply, every order capped at 300 bps of
slippage from the latest close.

Everything is deterministic: only the bars the harness sends are read, no
clock, no network, no files, no unseeded randomness. Standard library only.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- tuned parameters (picked on the dev window, robust across neighbours) ---
MOM_LOOK = 60          # bars of the momentum window
ENTER_BPS = 60         # 60-minute return that triggers a buy (bps)
EXIT_BPS = -40         # 60-minute return that triggers a sell (bps)
TAKE_PROFIT_BPS = 300  # sell when the gain from entry passes this (bps)
STOP_LOSS_BPS = -250   # sell when the loss from entry passes this (bps)
TRAIL_BPS = 120        # sell when the close trails this far under its peak (bps)
MAX_HOLD_BARS = 360    # sell after this many bars in one position
COOLDOWN_BARS = 5      # bars to wait after selling before re-entering a symbol
BASE_WEIGHT = 0.25     # fraction of equity per fresh buy
MAX_WEIGHT = 0.40      # never let one position pass this share of equity
REF_VOL_BPS = 5.0      # 1-minute volatility the size scaling is anchored to
EMA_PERIOD = 60        # bars of the trend filter average
ADD_MIN_BARS = 30      # bars after entry before a top-up is allowed
MAX_ADDS = 2           # top-ups per position
MAX_SLIPPAGE_BPS = 300  # cap on every order, measured from the latest close
MIN_NOTIONAL = 1_000_000  # 1 USDC, in quote units

SYMBOLS = ("NVDAX", "QQQX", "SPYX", "TSLAX")


class Trader:
    """Per-symbol state the protocol never sends: closes, entry and peak."""

    def __init__(self):
        self.closes = {s: [] for s in SYMBOLS}
        self.ema = {}
        self.entry_px = {}   # symbol -> blended entry close (price units)
        self.peak_px = {}    # symbol -> highest close seen while holding
        self.entry_bar = {}  # symbol -> batch seq of the first buy
        self.adds = {}       # symbol -> top-ups done
        self.last_sell = {s: -10 ** 9 for s in SYMBOLS}

    def note_fills(self, batch, seq):
        """Fold the previous reply's fills in: only a confirmed sell fill
        closes a position's tracking. A rejected sell leaves the position
        (and its entry, peak and top-up count) untouched, so a later retry
        still measures the gain from the true entry.

        The fill arrives in this batch, so the fill's bar is this batch's
        seq: fill_bar itself is the bar's time in milliseconds, never a seq,
        and must not be used as one (it would cool the symbol down forever).
        """
        for fill in batch.get("fills", []):
            if fill.get("side") != "sell" or fill.get("status") != "filled":
                continue
            s = fill.get("symbol")
            if s not in SYMBOLS:
                continue
            self.last_sell[s] = seq
            self.entry_px.pop(s, None)
            self.peak_px.pop(s, None)
            self.entry_bar.pop(s, None)
            self.adds.pop(s, None)

    def note_bar(self, state):
        for s in SYMBOLS:
            c = state.close(s)
            if c is None:
                continue
            hist = self.closes[s]
            hist.append(c)
            if s in self.ema:
                k = 2.0 / (EMA_PERIOD + 1)
                self.ema[s] = c * k + self.ema[s] * (1.0 - k)
            else:
                self.ema[s] = float(c)

    def ret_bps(self, s, look):
        hist = self.closes[s]
        if len(hist) <= look:
            return None
        return (hist[-1] / hist[-1 - look] - 1.0) * 10000.0

    def vol_bps(self, s):
        hist = self.closes[s]
        n = min(60, len(hist) - 1)
        if n < 1:
            return REF_VOL_BPS
        total = 0.0
        for j in range(len(hist) - n, len(hist)):
            total += abs(hist[j] / hist[j - 1] - 1.0) * 10000.0
        return total / n

    def vol_scale(self, s):
        v = self.vol_bps(s)
        scale = REF_VOL_BPS / v if v > 0.5 else REF_VOL_BPS / 0.5
        return min(1.5, max(0.5, scale))


TRADER = Trader()


def on_batch(state, batch):
    if state.warming_up:
        return []
    TRADER.note_fills(batch, state.seq)
    TRADER.note_bar(state)
    orders = []
    cash_left = state.cash
    equity = state.equity

    for s in SYMBOLS:
        close = state.close(s)
        if close is None:
            continue
        r_fast = TRADER.ret_bps(s, MOM_LOOK)
        if r_fast is None:
            continue
        held = state.positions.get(s)
        scale = TRADER.vol_scale(s)

        if held is not None:
            qty = held.qty
            entry = TRADER.entry_px.get(s, close)
            peak = max(TRADER.peak_px.get(s, close), close)
            TRADER.peak_px[s] = peak
            gain_bps = (close / entry - 1.0) * 10000.0 if entry > 0 else 0.0
            trail_bps = (peak / close - 1.0) * 10000.0 if close > 0 else 0.0
            held_bars = state.seq - TRADER.entry_bar.get(s, state.seq)
            if (r_fast < EXIT_BPS or gain_bps > TAKE_PROFIT_BPS
                    or gain_bps < STOP_LOSS_BPS or trail_bps > TRAIL_BPS
                    or held_bars > MAX_HOLD_BARS):
                # Sell the whole position. Tracking is cleared when the
                # fill comes back (see note_fills), not here: a rejected
                # sell must not lose the entry price.
                orders.append({"side": "sell", "symbol": s, "qty": qty,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
            elif (TRADER.adds.get(s, 0) < MAX_ADDS and gain_bps > 0
                    and r_fast > ENTER_BPS and held_bars > ADD_MIN_BARS):
                cur_val = state.value(s, qty)
                add = int(equity * BASE_WEIGHT * 0.5 * scale)
                add = min(add, int(equity * MAX_WEIGHT) - cur_val, cash_left,
                          state.weight_room(s))
                if add >= MIN_NOTIONAL:
                    orders.append({"side": "buy", "symbol": s,
                                   "notional_quote_units": add,
                                   "max_slippage_bps": MAX_SLIPPAGE_BPS})
                    cash_left -= add
                    TRADER.adds[s] = TRADER.adds.get(s, 0) + 1
                    # Blend the entry price toward this top-up's close, so
                    # the gain is still measured from the average cost.
                    old_cost = held.cost
                    if old_cost > 0:
                        TRADER.entry_px[s] = (
                            entry * old_cost + close * add) // (old_cost + add)
        else:
            if state.seq - TRADER.last_sell[s] < COOLDOWN_BARS:
                continue
            trend_ok = close > TRADER.ema[s]
            if r_fast > ENTER_BPS and trend_ok:
                notional = int(equity * BASE_WEIGHT * scale)
                notional = min(notional, int(equity * MAX_WEIGHT), cash_left,
                               state.weight_room(s))
                if notional >= MIN_NOTIONAL:
                    orders.append({"side": "buy", "symbol": s,
                                   "notional_quote_units": notional,
                                   "max_slippage_bps": MAX_SLIPPAGE_BPS})
                    cash_left -= notional
                    TRADER.entry_px[s] = close
                    TRADER.peak_px[s] = close
                    TRADER.entry_bar[s] = state.seq
                    TRADER.adds[s] = 0
    return orders


makefun_bars.run(on_batch)
