#!/usr/bin/env python3
"""DipSwing BTC bot for agent-fun/bars-replay/v1 (make.fun BTC race).

Reads newline-delimited JSON on stdin (hello, one batch per 1-minute bar,
done) and answers every batch with exactly one reply on stdout.

Strategy (long only, one position, full size) -- "DipSwing":
  * Entry A, dip-buy: the 12-bar return is at most -90 bps -- buy the dip
    with all cash. No trend filter: a sharp dip is the entry, whatever the
    medium trend did.
  * Entry B, breakout: the close breaks at least 25 bps above the highest
    close of the previous 24 bars -- buy the breakout with all cash. This
    catches trend days on which no dip ever comes.
  * Fallback entry: if no position has ever been held by bar 1200 and the
    120-bar return is at least 0, buy anyway, so a flat window still trades
    at least once (the guardrail needs one filled trade).
  * Exit (sell everything): take profit at +350 bps on position value vs
    cost, a trailing stop of 250 bps from the peak value since entry, or a
    hard stop 400 bps below the entry close. The fallback trade uses
    tighter exits (+150 / 100 / 150 bps).
  * No trade is ever placed during warm-up bars.

Everything is deterministic: no clock, no environment, no randomness, no
network, no files. All arithmetic is integer (basis points). The bot reads
its position from the account each batch, so a rejected fill simply means
the entry signal fires again on the next bar.
"""

import json
import sys

SYMBOL = "CBBTC"
BPS = 10_000

# Strategy parameters (basis points unless noted).
DIP_WINDOW = 12           # bars over which the dip is measured
DIP_BPS = 90              # buy when the 12-bar return is at most -90 bps
BRK_WINDOW = 24           # bars whose highest close the breakout beats
BRK_BPS = 25              # buy when the close is >= 25 bps above that high
TREND_WINDOW = 120        # bars over which the fallback trend is measured
TP_BPS = 350              # take profit on position value vs cost
TRAIL_BPS = 250           # trailing stop from the peak value since entry
SL_BPS = 400              # hard stop below the entry close
FB_BAR = 1200             # earliest bar for the fallback entry
FB_TP_BPS = 150           # fallback take profit
FB_TRAIL_BPS = 100        # fallback trailing stop
FB_SL_BPS = 150           # fallback hard stop
MAX_SLIPPAGE_BPS = 100    # max slippage vs the latest close, per order


def bps_change(now, then):
    """Return (now / then - 1) in basis points, integer, floored."""
    return (now * BPS // then) - BPS


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.capital = int(hello["capital"]["quote_units"])
        self.quote_scale = int(hello["capital"]["quote_scale"])
        self.symbols = {s["symbol"]: s for s in hello["symbols"]}
        self.warmup_bars = int(hello.get("warmup_bars") or 0)
        self.min_notional = int(hello["fees"]["min_notional_quote_units"])
        # Closes of CBBTC by bar, in arrival order (ints at price_scale).
        self.closes = []
        # Position bookkeeping, reset whenever flat.
        self.peak_value = None    # highest position value since entry
        self.entry_close = None   # close at the bar the buy was decided on
        self.fb_mode = False      # True while holding a fallback position
        self.ever_held = False    # True once a position has been observed

    def close(self):
        return self.closes[-1] if self.closes else None

    def value(self, qty, price):
        """Position value in quote units at a close price (integer)."""
        s = self.symbols[SYMBOL]
        return qty * price * (10 ** self.quote_scale) // (
            10 ** (int(s["qty_scale"]) + int(s["price_scale"])))

    def on_batch(self, batch):
        seq = int(batch["seq"])
        for bar in batch.get("bars", []):
            if bar["symbol"] == SYMBOL:
                self.closes.append(int(bar["c"]))
        account = batch.get("account") or {}
        cash = int(account.get("cash_quote_units") or 0)
        pos = None
        for p in account.get("positions", []):
            if p["symbol"] == SYMBOL:
                pos = p
        if pos is not None:
            self.ever_held = True
        if self.warmup_bars and seq < self.warmup_bars:
            return []
        if pos is None:
            self.peak_value = None
            self.entry_close = None
            self.fb_mode = False
            return self.maybe_buy(seq, cash)
        qty = int(pos["qty"])
        cost = int(pos["cost_quote_units"])
        price = self.close()
        if price is None or qty <= 0 or cost <= 0:
            return []
        value = self.value(qty, price)
        if self.peak_value is None or value > self.peak_value:
            self.peak_value = value
        if self.entry_close is None:
            self.entry_close = price
        gain = bps_change(value, cost)
        trail = (self.peak_value - value) * BPS // self.peak_value
        loss = (self.entry_close - price) * BPS // self.entry_close
        tp = FB_TP_BPS if self.fb_mode else TP_BPS
        tr = FB_TRAIL_BPS if self.fb_mode else TRAIL_BPS
        sl = FB_SL_BPS if self.fb_mode else SL_BPS
        if gain >= tp or trail >= tr or loss >= sl:
            return [{"side": "sell", "client_id": "s%d" % seq, "symbol": SYMBOL,
                     "qty": str(qty), "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        return []

    def maybe_buy(self, seq, cash):
        price = self.close()
        if price is None or cash < self.min_notional:
            return []
        n = len(self.closes)
        # Fallback: one participation trade late in a window that never fired.
        if not self.ever_held and seq >= FB_BAR and n > TREND_WINDOW:
            if bps_change(price, self.closes[-1 - TREND_WINDOW]) >= 0:
                self.entry_close = price
                self.fb_mode = True
                return [{"side": "buy", "client_id": "b%d" % seq, "symbol": SYMBOL,
                         "notional_quote_units": str(cash),
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        # Entry A: dip-buy.
        if n > DIP_WINDOW and bps_change(price, self.closes[-1 - DIP_WINDOW]) <= -DIP_BPS:
            self.entry_close = price
            self.fb_mode = False
            return [{"side": "buy", "client_id": "b%d" % seq, "symbol": SYMBOL,
                     "notional_quote_units": str(cash),
                     "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        # Entry B: breakout above the previous BRK_WINDOW closes' high.
        if n > BRK_WINDOW:
            high = max(self.closes[-1 - BRK_WINDOW:-1])
            if bps_change(price, high) >= BRK_BPS:
                self.entry_close = price
                self.fb_mode = False
                return [{"side": "buy", "client_id": "b%d" % seq, "symbol": SYMBOL,
                         "notional_quote_units": str(cash),
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        return []


def main():
    hello = None
    bot = None
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            hello = msg
            bot = Bot(hello)
        elif kind == "batch":
            orders = bot.on_batch(msg)
            sys.stdout.write(json.dumps(
                {"type": "reply", "seq": int(msg["seq"]), "orders": orders},
                separators=(",", ":")) + "\n")
            sys.stdout.flush()
        elif kind == "done":
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())
