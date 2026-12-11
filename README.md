# PCSO lotto results

Daily results for the 6-number games (6/42, 6/45, 6/49, 6/55, 6/58), updated by GitHub Actions at 11:30 PM Philippine time.

- `data/results.csv`: one row per game per draw. History from Jan 2023.
- `data/etl_log.csv`: one row per run (time, rows added, status, notes).
- `winners_source`: `official` (history), `inferred` (jackpot dropped at the next draw, so at least 1 winner, count not exact) or `pending` (latest draw, known after the next draw).
- `check`: `ok`, `single_source`, or `mismatch_...` when GMA and Philstar disagree.

Run by hand: Actions tab > Daily PCSO results > Run workflow.
