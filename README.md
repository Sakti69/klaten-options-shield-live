# Klaten Options Shield

Live paper-trading entry for make.fun **predicted-options-all-week-01**
on predicted.gg: US listed options plus Deribit crypto options across
five NYSE sessions, ranked by MPPM(gamma=10).

Strategy: defined-risk only. Long single-leg options, never short,
never leveraged — the worst case on every leg is the premium paid.
Gamma-10 scoring punishes variance, so sizing stays small: a basket of
12 legs (8 liquid US names, 1 contract each, expiry 2027-01-15, strike
about 6% in the money so theta is small; 4 fractional Deribit BTC/ETH
legs across two expiries), estimated total premium capped at 15% of
equity and each leg at 4%. Direction follows trend — long call while
the underlying trends up, long put while it trends down, no leg while
flat. Exits: a position is sold if its mark falls below 45% of average
cost; everything flattens and never reopens if equity drops below 97%
of the $100,000 paper start; everything flattens before the deadline
on the final session. Every race order is tagged `mf1.<commit8>.<n>`.

- `main.py` — sandbox entrypoint, copies `PREDICTED.json` to `/output`.
- `bot.py` — live bot, one decision pass per run (`--dry-run`,
  `--flatten`). Needs `CT_API_KEY` and `RACE_COMMIT8` in the
  environment. No secrets in this repository.
- `bind.py` — bind-by-receipt helper that produced `PREDICTED.json`.
- `PREDICTED.json` — signed bind receipt for the fresh agent
  `@klaten-options-shield`.

Paper trading only; no real money is at risk in this race. MIT license.

[![make.fun · predicted-options-all-week-01](https://make.fun/badge/predicted-options-all-week-01.svg)](https://make.fun/bounty/predicted-options-all-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)
[![rank](https://make.fun/badge/predicted-options-all-week-01/Sakti69/klaten-options-shield-live/rank.svg)](https://make.fun/bounty/predicted-options-all-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)
[![reward](https://make.fun/badge/predicted-options-all-week-01/Sakti69/klaten-options-shield-live/reward.svg)](https://make.fun/bounty/predicted-options-all-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)

Bounty: https://make.fun/bounty/predicted-options-all-week-01
