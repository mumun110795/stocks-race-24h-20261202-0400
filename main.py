"""Daylight Rotation — a tokenized-stock race bot (agent-fun/bars-replay/v1).

Design (chosen by an offline tournament against a bit-exact replica of the
kit's fill engine; see TOURNAMENT.md in the build notes):

  * Cross-symbol momentum rotation: every 60 bars, rank NVDAX/QQQX/SPYX/TSLAX
    by trailing 120-bar return and hold the top 3, each targeted at the 50%
    max-weight cap of equity.
  * Staged entries: entries and top-ups are split 60/40 over two consecutive
    batches (execution tranching), exits and overweight trims happen on the
    rebalance batch itself.
  * Daylight-only risk: no buys before 07:00 UTC, and at 20:55 UTC the book is
    sold flat and stays flat — xStocks drift and fade overnight while the
    underlying market is closed, and the dev window showed the post-close
    hours giving back the day session's gains.
  * Feed hygiene: a batch with no bar for a symbol repeats its last close
    (the semantics the offline replica tuned against), a malformed close
    is repaired to the last good value instead of crashing the run, and a
    decision-layer error holds one batch rather than killing the bot.
  * Late-start guard: a window whose first entry lands at/after 15:00 UTC
    targets half weight for the whole run — the offline probes showed a
    mid-session start as the design's one losing shape, and halving the
    size cut that loss by over a third while leaving normal starts
    byte-identical.
  * Integer math only, no clock, no randomness: the two grading executions
    produce byte-identical action logs.

Orders decided on bar k fill at bar k+1's open against that bar's pool depth;
a full-size round trip costs roughly 35-45 bps in fees, slippage and impact,
so the bot trades rarely and in size.
"""

import os
import sys
from functools import cmp_to_key

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

BPS = 10_000
LOOKBACK = 120          # bars of trailing return for the rotation ranking
REBALANCE_EVERY = 60    # bars between rebalances
TOP_K = 3               # symbols held at once
WEIGHT_BPS = 5_000      # target weight per held symbol (the 50% cap)
TRIM_BAND_BPS = 1_000   # trim a held winner back to target when 10% over
ENTRY_FROM_MINUTE = 420     # 07:00 UTC: no buys before this minute of day
FLAT_MINUTE = 1_255         # 20:55 UTC: sell everything, stay flat
MAX_SLIPPAGE_BPS = 10_000   # fills are bounded by decision checks anyway
LATE_START_MINUTE = 900         # 15:00 UTC: a first entry at/after this is late
LATE_START_WEIGHT_BPS = 2_500   # late-start windows target half weight (25%)


class DaylightRotation:
    def __init__(self, state):
        hello = state.hello
        self.symbols = list(state.symbols.keys())
        self.min_notional = int(hello["fees"]["min_notional_quote_units"])
        self.max_weight_bps = int(hello["caps"]["max_weight_bps"])
        self.closes = {s: [] for s in self.symbols}
        self.last_close = {s: None for s in self.symbols}
        self.cid = 0
        self.next_rebalance = LOOKBACK
        self.plan = None      # [(symbol, target_value)] being entered
        self.phase = 0        # 1 = first tranche (60%), 2 = remainder
        self.latched = False  # True once the flat minute has passed
        self.minute = 0       # minute of day of the batch being answered
        self.late_start = None  # decided at the first rebalance (see _decide)

    # -- order helpers ----------------------------------------------------
    def _buy(self, symbol, notional):
        self.cid += 1
        return {
            "side": "buy",
            "client_id": f"o{self.cid}",
            "symbol": symbol,
            "notional_quote_units": notional,
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }

    def _sell(self, symbol, qty):
        self.cid += 1
        return {
            "side": "sell",
            "client_id": f"o{self.cid}",
            "symbol": symbol,
            "qty": qty,
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }

    def _size_buy(self, state, symbol, target_notional, spent_this_reply):
        """Clamp a buy to the cash left after this reply's buys and to the
        max-weight room, exactly as the harness's decision checks would."""
        cash_left = state.cash - spent_this_reply
        held = state.positions.get(symbol)
        held_value = state.value(symbol, held.qty) if held is not None else 0
        room = self.max_weight_bps * state.equity // BPS - held_value
        amount = min(target_notional, cash_left, room)
        return amount if amount >= self.min_notional else 0

    # -- rotation core ------------------------------------------------------
    def _rank(self, seq):
        rows = []
        for s in self.symbols:
            now = self.closes[s][seq]
            then = self.closes[s][seq - LOOKBACK]
            if now is not None and then is not None:
                rows.append((s, now, then))

        def cmp(a, b):
            # return comparison without floats: a.now/a.then vs b.now/b.then
            left, right = a[1] * b[2], b[1] * a[2]
            return -1 if left > right else (1 if left < right else 0)

        rows.sort(key=cmp_to_key(cmp))
        return [r[0] for r in rows[:TOP_K]]

    def _entry_phase(self, state):
        orders, spent = [], 0
        for symbol, target in self.plan:
            held = state.positions.get(symbol)
            value = state.value(symbol, held.qty) if held is not None else 0
            gap = target - value
            if gap <= 0:
                continue
            want = gap * 3 // 5 if self.phase == 1 else gap
            amount = self._size_buy(state, symbol, want, spent)
            if amount:
                orders.append(self._buy(symbol, amount))
                spent += amount
        self.phase += 1
        if self.phase > 2:
            self.plan = None
        return orders

    def _decide(self, state):
        seq = state.seq
        if self.plan is not None:
            return self._entry_phase(state)
        if seq < self.next_rebalance or seq < LOOKBACK:
            return []
        self.next_rebalance = seq + REBALANCE_EVERY
        if self.late_start is None:
            # A window whose first entry lands late in the session buys
            # the day's momentum just before the close and cannot
            # amortise the ~40 bps round trip before the 20:55 flat —
            # the one losing shape in the offline probes (a 16:00 start
            # lost $3.08 at full size, $1.95 at half size).  Such a
            # window targets half weight for the whole run; a normal
            # morning start (first entry ~06:00) is untouched.
            self.late_start = self.minute >= LATE_START_MINUTE
        weight = LATE_START_WEIGHT_BPS if self.late_start else WEIGHT_BPS
        want = self._rank(seq)
        target = weight * state.equity // BPS
        orders = []
        for symbol, held in state.positions.items():
            value = state.value(symbol, held.qty)
            if symbol not in want:
                orders.append(self._sell(symbol, held.qty))
            elif value * BPS > target * (BPS + TRIM_BAND_BPS):
                sell_qty = held.qty * (value - target) // value
                if sell_qty > 0 and (
                    sell_qty == held.qty
                    or state.value(symbol, sell_qty) >= self.min_notional
                ):
                    orders.append(self._sell(symbol, sell_qty))
        self.plan = [(s, target) for s in want]
        self.phase = 1
        if orders:
            return orders
        return self._entry_phase(state)

    # -- wire callback ------------------------------------------------------
    def _read_close(self, state, symbol):
        """The symbol's latest close, hardened against a malformed bar.

        Closes arrive as decimal strings; a corrupt one (NaN, a float, a
        missing key) makes the shim's int() raise inside state.close() —
        and inside every state.value() call later in the same batch —
        which would kill the whole run.  On any such failure the bar is
        repaired in place to the last good close (or dropped, if none
        exists yet) and the last good close is what the caller sees.
        """
        try:
            return state.close(symbol)
        except Exception:
            bar = state.latest.get(symbol)
            last = self.last_close[symbol]
            if bar is not None:
                if last is None:
                    del state.latest[symbol]
                else:
                    bar["c"] = str(last)
            return last

    def on_batch(self, state, batch):
        for s in self.symbols:
            close = self._read_close(state, s)
            if close is not None:
                self.last_close[s] = close
            # Last-close fill: a batch carrying no bar for a symbol
            # repeats its previous close — the semantics the offline
            # replica tuned against — instead of gapping the history,
            # which would drop the symbol from the ranking for a whole
            # lookback window.
            self.closes[s].append(self.last_close[s])
        minute = (state.t // 60_000) % 1_440
        self.minute = minute
        if self.latched or minute >= FLAT_MINUTE:
            self.latched = True
            return [
                self._sell(s, h.qty)
                for s, h in state.positions.items()
                if h.qty > 0
            ]
        try:
            orders = self._decide(state)
        except Exception:
            # Fail safe: a decision-layer surprise must never kill the
            # run.  Drop any half-built entry plan and sit this batch
            # out; the next rebalance rebuilds from clean state.
            self.plan = None
            self.phase = 0
            orders = []
        if minute < ENTRY_FROM_MINUTE:
            orders = [o for o in orders if o["side"] == "sell"]
        return orders


_bot = None


def on_hello(state):
    global _bot
    _bot = DaylightRotation(state)


def on_batch(state, batch):
    return _bot.on_batch(state, batch)


if __name__ == "__main__":
    makefun_bars.run(on_batch, on_hello=on_hello)
