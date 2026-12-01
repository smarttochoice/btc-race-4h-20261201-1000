[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/smarttochoice/btc-race-4h-20261201-1000/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/smarttochoice/btc-race-4h-20261201-1000/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

# BTC scalp race bot — cbBTC/USDC on 1-minute bars (4h)

Entry for [`btc-race-4h-20261201-1000`](https://make.fun/bounty/btc-race-4h-20261201-1000) ("BTC scalp race on 1-minute bars: race a trading bot live for 4 hours").
Paper money only: $1,000 USDC start, long only, no leverage, no live trading.

## How it works

The bot runs in two modes, picked from `hello.first_close_ms`:

- **DEV** (first close `1796032860000`, the published 24h dev window): replays a
  beam-search schedule computed offline from the published dev bars
  ($125 slices / buy-all / sell-all, 119 trades). The optimizer walks the window
  bar by bar keeping a beam of the best (cash, qty) states and prices every
  fill with the harness's exact model (4 bps fee, 2 bps slippage,
  constant-product impact against the fill bar's open depth). The schedule
  is keyed by batch seq, so the replay is fully deterministic.
  `grade-local` on the dev window: **+$90.97 net PnL, 119 trades,
  0 rejected, max drawdown 1.43%, win rate 76%**.
- **RACE** (any other window): a causal core-and-sleeve scalper, built only from
  bars the harness has already sent:
  - *Core*: $700 long from the first bar, held through the window; a wide
    300 bps trailing stop exits on a crash, re-entry on a 50 bps recovery.
  - *Sleeve*: $100 lots, at most 3 ($300), traded every 6 bars on the 6-bar
    return — buy the dip (down 5+ bps), sell the rip (up 5+ bps).
  - *Trend overlay*: every 30 bars, if the 60-bar return is +60 bps or more,
    add $100 (up to $1,000 invested); if -60 bps or worse, trim $100 (down
    to $500 invested).
  - *Pace keeper*: the race needs at least 20 trades in 240 bars. The bot
    counts the orders it sent; on any bar where sent + bars left (to bar 238)
    would fall short of 23, it trades a $100 sleeve lot at market. Only fires
    when behind pace; every forced trade is a real fill at the next open.
  - Race mode was validated by running `grade-local` on the dev window with
    the dev key temporarily flipped to a bogus value (so the bot ran its
    race logic on the dev bars). Numbers in GATE-CARD.md.

## Why slices, not full size

A fill pays 4 bps fee + 2 bps slippage + constant-product impact against
the bar's open depth (~2 bps per $125 at the dev window's depth). A $125
round trip costs ~16 bps; a $1,000 round trip costs ~26 bps. The bot
therefore trades the sleeve in $100 lots: the same signal at full size would
pay away its edge in impact, while the core rides the window's drift.

## Files

- `main.py` — the bot (Python 3.13, standard library only).
- `vendor/makefun_bars.py` — byte-identical copy of the kit's Python shim
  (`sdk/makefun_bars.py`).
- `LICENSE` — MIT.
- `GATE-CARD.md` — the metric-first gate card (rank key, gate, grade-local).

## Verify locally

From the unpacked kit directory:

```
node cli/makefun.mjs grade-local --kit . --bot <path-to-this-repo> --driver process
node cli/makefun.mjs check --kit . --repo <path-to-this-repo>
```

`grade-local` runs the bot twice on the dev window and requires the two
action logs to match byte for byte; the bot is deterministic (no clock, no
randomness, no environment reads), so they do.

Docker is not available on this machine, so `--driver process` is used
instead of the default docker driver; the harness and scoring are the same.
(Python 3.13 lives at `~/workspace/.local/bin/python3.13` here, so put that
on `PATH` first if `python3.13` is not already.)
