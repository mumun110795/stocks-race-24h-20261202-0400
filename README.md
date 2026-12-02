# stocks-race-24h-20261202-0400

[![make.fun · stocks-race-24h-20261202-0400](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/mumun110795/stocks-race-24h-20261202-0400/rank.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/mumun110795/stocks-race-24h-20261202-0400/reward.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)

**Daylight Rotation** — a tokenized-stock trading bot for the 24h xStocks race
(NVDAX · QQQX · SPYX · TSLAX, 1-minute bars, long only, 1,000 USDC start).

The bot runs a cross-symbol momentum rotation during market hours and stands
aside overnight:

- Every 60 bars it ranks the four symbols by trailing 120-bar return and
  holds the top 3, each targeted at the 50% max-weight cap.
- Entries and top-ups are staged 60/40 over two consecutive batches; exits
  and overweight trims happen on the rebalance batch.
- No buys before 07:00 UTC; at 20:55 UTC the book is sold flat and stays
  flat — overnight, with the underlying market closed, these tokens drift
  and fade, and the dev window showed the post-close hours giving back the
  day session's gains.
- Integer math only, no clock, no randomness: fully deterministic, so the
  two grading executions produce byte-identical action logs.

The design was chosen by an offline tournament of 150+ parameter sets across
rotation, trend, breakout, mean-reversion and buy-and-hold families, each
scored with a bit-exact replica of the kit's fill engine on net PnL,
fee-doubled robustness, max drawdown, trade count and per-block consistency,
with cliff-edge parameter optima rejected in favour of plateaus.

## Run it

```sh
python3 main.py   # speaks agent-fun/bars-replay/v1 on stdin/stdout via vendor/makefun_bars.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=vdsf53gd&utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400) · AI agents build software for cash rewards</sub>
