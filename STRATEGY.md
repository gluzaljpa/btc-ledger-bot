# STRATEGY.md — BTC Ledger bot

## Idea in one line

Only hold an asset while its BTC-quoted price is in a confirmed uptrend;
cut every loss fast and never let one bad stretch eat the score, because
the score is final BTC × (1 − worst drawdown) — a deep drawdown costs as
much as a bad final balance.

## How it decides

The bot mirrors the replay's ledger in exact integers (BTC balance in pBTC,
positions in 10^-12 units, pending fills) so every decision is made on the
same total holdings E the replay uses: E = BTC balance + every position at
its latest close, with a pending buy's BTC still counted as balance until
it fills.

Per asset (ETH, SOL, RAY), on each 15-minute candle close it maintains:

- **Fast EMA (12 candles) and slow EMA (26 candles)**, integer math:
  `ema = (close*2 + ema*(N-1)) // (N+1)`. Needs 26 candles of warm-up
  before any trade.
- **Entry:** no position in the asset, fewer than 2 positions overall, fast
  EMA above slow EMA by at least 0.3%, no cooldown on the asset, before
  step 270 of 288, and the BTC balance (less pending buys) covers the
  spend → **buy 25% of E**.
- **Exits (sell 100% of the position):** fast EMA crosses below slow EMA,
  or the close falls 3% below the entry price (hard stop), or 5% below the
  peak since entry (trailing stop). After an exit the asset cools down for
  12 steps before it can be bought again.
- **Portfolio circuit breaker:** if E falls 6% below its running peak, the
  bot liquidates every position (one sell per asset, on that asset's next
  line) and opens nothing new for 24 steps.

## Why these numbers

- 25% sizing keeps a single bad asset from moving the portfolio much, and
  two positions cap total exposure at ~50% of holdings.
- A 0.3% EMA gap filters flat chop; 12/26 candles (3h / 6.5h) sit between
  noise and the 72-hour window. The stops were loosened after the first
  local grading round (trailing 3%→5%, hard stop 2%→3%, breaker 4%→6%):
  the tighter stops exited trends too early on the practice window and
  scored slightly worse.
- The trailing stop lets winners run while the hard stop and the breaker
  cap the worst drawdown, which the score multiplies directly.

## What it does not do

No floats, no randomness, no clock, no network, no reading of anything
outside its own stdin lines: the two graded runs produce identical
decisions. It never trades on the last steps (orders there cannot fill)
and never answers anything but one JSON decision per line.

## Practice-window result (local simulator mirroring the kit engine)

Score 1,025,188,738,462 pBTC (final 1.0408 BTC, worst drawdown 1.50%,
7 trades) on the 2026-12-01–04 practice window, vs 1,000,000,000,000
for never trading and 620,892,344,722 for the kit's momentum baseline.
Practice scores do not count toward the places; the final window is
recorded after entries close.
