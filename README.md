# btc-ledger-bot

A small, deterministic BTC-quoted trend-following bot for ETH, SOL and RAY.
It reads 15-minute candles on stdin (one JSON line per asset per step) and
writes one JSON trading decision per line on stdout. No floats, no
randomness, no clock, no network — the same input always produces the same
decisions.

## Strategy

Only hold an asset while its BTC-quoted price is in a confirmed uptrend,
and cut every loss fast. Per asset it tracks fast (12) and slow (26) EMAs
in exact integer arithmetic:

- **Entry:** fast EMA above slow EMA by at least 0.3%, fewer than 2 open
  positions, no cooldown on the asset → buy 25% of total holdings.
- **Exit:** fast EMA crosses below slow EMA, or price falls 3% below the
  entry (hard stop), or 5% below the peak since entry (trailing stop).
- **Circuit breaker:** if total holdings fall 6% below their running peak,
  liquidate everything and pause new entries for 24 steps.

The bot mirrors the ledger in exact integers (BTC balance in pBTC,
positions in 10^-12 units, pending fills), so every decision is made on
the same total holdings the exchange-side replay uses. See
[STRATEGY.md](STRATEGY.md) for the full reasoning and the numbers behind
each parameter.

## Protocol

One JSON candle line in on stdin per asset per 15-minute step, in the
order ETH, SOL, RAY. Prices are decimal integer strings in pBTC (10^-12
BTC) per whole unit. One JSON decision out per line, then stdin closes
and the program exits.

Input line:

```json
{"asset": "ETH", "t": 1764902400000, "open": "123456789012", "close": "123500000000"}
```

Output line — one of:

```json
{"action": "hold"}
{"action": "buy", "pct": 25}
{"action": "sell", "pct": 100}
```

A buy/sell is a whole percent of total holdings, fills at the asset's
next candle open with a 0.3% fee. Anything that is not a well-formed
decision counts as hold.

## Run it

```bash
python3 main.py < candles.jsonl
```

Python 3.8+ with no third-party dependencies.

## Backtest

On a local simulator mirroring the exchange replay, 2026-12-01–04
practice window (288 steps of 15 minutes):

- **Bot:** 1.0408 BTC final, 1.50% worst drawdown, 7 trades
- **Never trading:** 1.0000 BTC
- **Momentum baseline:** 0.788 BTC

Practice results only — they do not count toward any live ranking.

## License

MIT — see [LICENSE](LICENSE).
