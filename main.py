# BTC Ledger bot: integer EMA trend follower with a full ledger mirror.
#
# Protocol (agent-fun/btc-ledger/v1): one JSON candle line in on stdin per
# asset per 15-minute step (ETH, SOL, RAY, in that order), one JSON decision
# out per line, then stdin closes and the program exits. Prices are decimal
# integer strings in pBTC (10^-12 BTC) per whole unit. A buy/sell is a whole
# percent (20-100) of total holdings E, fills at the asset's next candle open
# with a 0.3% fee; anything that is not a well-formed decision counts as hold.
#
# Strategy (see STRATEGY.md): only buy an asset in a confirmed uptrend
# (fast EMA 12 above slow EMA 26 by 0.2%), 25% of holdings per position, at
# most 2 positions at once; exit on EMA cross-down, a 2% hard stop below the
# entry, or a 3% trailing stop below the peak since entry; a 4% portfolio
# drawdown liquidates everything and cools down for 24 steps. The bot mirrors
# the ledger in exact integers (balance, positions, pending fills) so its
# decisions are made on the same E the replay uses. No floats, no randomness,
# no clock, no I/O besides stdin/stdout: the two graded runs are identical.

import json
import sys

STEP_MS = 15 * 60_000
SCALE = 10**12
FEE_NUM = 9970  # 0.3% fee: keep 9970/10000
FEE_DEN = 10000

FAST_N = 12
SLOW_N = 26
BUY_PCT = 25
SELL_PCT = 100
ENTRY_ABOVE_BPS = 30    # fast EMA must exceed slow EMA by 0.3% to enter
TRAILING_BPS = 500      # exit 5% below the peak since entry
HARD_STOP_BPS = 300     # exit 3% below the entry price
BREAKER_BPS = 600       # 6% portfolio drawdown -> liquidate all
BREAKER_COOLDOWN = 24   # steps of no new entries after a breaker
EXIT_COOLDOWN = 12      # steps of no re-entry in an asset after an exit
MAX_POSITIONS = 2
WARMUP = 26             # candles of history before any entry
LAST_ENTRY_STEP = 270   # stop opening new positions near the end (288 steps)
ASSETS = ("ETH", "SOL", "RAY")

HOLD = {"action": "hold"}


class AssetView:
    __slots__ = ("ema_fast", "ema_slow", "count", "last_close", "qty",
                 "entry", "peak", "cooldown_until", "pending")

    def __init__(self):
        self.ema_fast = 0
        self.ema_slow = 0
        self.count = 0
        self.last_close = 0
        self.qty = 0
        self.entry = 0
        self.peak = 0
        self.cooldown_until = -1
        # pending: None or ("buy", t_decided, spend) / ("sell", t_decided, qty)
        self.pending = None


def main():
    views = {a: AssetView() for a in ASSETS}
    balance = SCALE  # 1 BTC in pBTC
    step = -1
    cur_t = None
    peak_e = SCALE
    breaker_until = -1

    src = sys.stdin.buffer
    out = sys.stdout

    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        try:
            c = json.loads(line)
        except (ValueError, RecursionError):
            out.write('{"action":"hold"}\n')
            out.flush()
            continue
        if not isinstance(c, dict):
            out.write('{"action":"hold"}\n')
            out.flush()
            continue
        asset = c.get("asset")
        t = c.get("t")
        open_s = c.get("open")
        close_s = c.get("close")
        if (asset not in views or type(t) is not int
                or not (isinstance(open_s, str) and open_s.isascii() and open_s.isdigit())
                or not (isinstance(close_s, str) and close_s.isascii() and close_s.isdigit())
                or len(open_s) > 20 or len(close_s) > 20):
            out.write('{"action":"hold"}\n')
            out.flush()
            continue
        o = int(open_s)
        k = int(close_s)
        if o <= 0 or k <= 0:
            out.write('{"action":"hold"}\n')
            out.flush()
            continue

        view = views[asset]
        if cur_t is None or t != cur_t:
            step += 1
            cur_t = t

        # A pending order decided on this asset's previous line filled at this
        # candle's open only when this is the very next step; otherwise the
        # replay rejected it (no candle at the next step) and nothing changed.
        pend = view.pending
        if pend is not None:
            view.pending = None
            if t == pend[1] + STEP_MS:
                if pend[0] == "buy":
                    spend = pend[2]
                    qty = ((spend * FEE_NUM // FEE_DEN) * SCALE) // o
                    if qty > 0:
                        balance -= spend
                        view.qty += qty
                else:  # sell
                    qty = pend[2]
                    if qty > view.qty:
                        qty = view.qty
                    if qty > 0:
                        proceeds = ((qty * o // SCALE) * FEE_NUM) // FEE_DEN
                        balance += proceeds
                        view.qty -= qty

        # Update trend state on this candle's close.
        if view.count == 0:
            view.ema_fast = k
            view.ema_slow = k
        else:
            view.ema_fast = (k * 2 + view.ema_fast * (FAST_N - 1)) // (FAST_N + 1)
            view.ema_slow = (k * 2 + view.ema_slow * (SLOW_N - 1)) // (SLOW_N + 1)
        view.count += 1
        view.last_close = k

        # Total holdings E: balance plus every position at its latest close.
        e = balance
        for a in ASSETS:
            v = views[a]
            if v.qty and v.last_close:
                e += v.qty * v.last_close // SCALE
        if e > peak_e:
            peak_e = e
        if e * 10000 < peak_e * (10000 - BREAKER_BPS):
            breaker_until = step + BREAKER_COOLDOWN

        breaker = step <= breaker_until
        decision = HOLD

        if view.qty > 0:
            if k > view.peak:
                view.peak = k
            cross_down = view.count >= WARMUP and view.ema_fast < view.ema_slow
            if (breaker
                    or k * 10000 < view.peak * (10000 - TRAILING_BPS)
                    or k * 10000 < view.entry * (10000 - HARD_STOP_BPS)
                    or cross_down):
                q = e * SCALE // k
                if q > view.qty:
                    q = view.qty
                if q > 0:
                    view.pending = ("sell", t, q)
                    view.cooldown_until = step + EXIT_COOLDOWN
                    decision = {"action": "sell", "pct": SELL_PCT}
        else:
            positions = sum(1 for a in ASSETS if views[a].qty > 0)
            if (not breaker
                    and step < LAST_ENTRY_STEP
                    and step > view.cooldown_until
                    and view.count >= WARMUP
                    and positions < MAX_POSITIONS
                    and view.ema_fast * 10000 > view.ema_slow * (10000 + ENTRY_ABOVE_BPS)):
                spend = e * BUY_PCT // 100
                pending_spends = sum(
                    v.pending[2] for v in views.values()
                    if v.pending is not None and v.pending[0] == "buy")
                if spend > 0 and balance - pending_spends >= spend:
                    view.pending = ("buy", t, spend)
                    view.entry = k
                    view.peak = k
                    decision = {"action": "buy", "pct": BUY_PCT}

        out.write(json.dumps(decision, separators=(",", ":")) + "\n")
        out.flush()


main()
