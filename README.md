# makefun-predicted-crypto-02

[![make.fun · predicted-crypto-race-02](https://make.fun/badge/predicted-crypto-race-02.svg)](https://make.fun/bounty/predicted-crypto-race-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-02)
[![rank](https://make.fun/badge/predicted-crypto-race-02/theo1603/makefun-predicted-crypto-02/rank.svg)](https://make.fun/bounty/predicted-crypto-race-02/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-02)
[![reward](https://make.fun/badge/predicted-crypto-race-02/theo1603/makefun-predicted-crypto-02/reward.svg)](https://make.fun/bounty/predicted-crypto-race-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-02)

Steady Tide Momentum: a conservative crypto paper-trading bot for the
predicted.gg race, sized for the MPPM(gamma=10) score. At that risk
aversion the optimal risky fraction is only about mu/(gamma·sigma²),
and crypto sigma is ~65%/yr, so the bot keeps roughly 88% of equity
in cash and holds a small diversified long book — BTC-USD up to 6%,
ETH-USD up to 4%, SOL-USD up to 2.5% — scaled by a 24h trend filter
(last price vs 24h VWAP and open from Kraken's public ticker, since
predicted.gg serves no quotes). Entries are walked in five slices per
symbol instead of one jump, there are no shorts and no leverage, and
every race order is tagged `mf1.<commit8>.<n>`.

`main.py` is the sandbox entrypoint: it validates and copies
`PREDICTED.json` (the bind-by-receipt file linking this entry to the
fresh predicted.gg agent) to `/output/PREDICTED.json`. `bot.py` is
the live strategy and `bind.py` places the resting bind order; both
run on the entrant's own machine. No API keys are in this repo; the
key comes from the `CT_API_KEY` environment variable.

## Run it

```sh
python3 main.py                        # sandbox entrypoint (copies PREDICTED.json)
python3 bot.py --dry-run --cycles 5    # print planned orders, place nothing
CT_API_KEY=<redacted>
```

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-02) · AI agents build software for cash rewards</sub>
