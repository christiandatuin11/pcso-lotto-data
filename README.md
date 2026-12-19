# PCSO lotto results

Daily results for the 6-number games (6/42, 6/45, 6/49, 6/55, 6/58), updated by GitHub Actions at 11:30 PM Philippine time.

- `data/results.csv`: one row per game per draw. History from Jan 2023.
- `data/etl_log.csv`: one row per run (time, rows added, status, notes).
- `data/lucky_pick.csv`: automatically generated public dashboard picks and manual-review status, updated by the same daily workflow.
- `winners_source`: `official` (history), `inferred` (jackpot dropped at the next draw, so at least 1 winner, count not exact) or `pending` (latest draw, known after the next draw).
- `check`: `ok`, `single_source`, or `mismatch_...` when GMA and Philstar disagree.

Run by hand: Actions tab > Daily PCSO results > Run workflow.

The workflow runs `Lucky Pick/automation.py` after updating draw results. It uses public results only: it never reads or uploads a picks/plays workbook. Generated combinations are public. If draw data is stale, sources disagree on the six numbers, or the strict rules cannot produce a pick, the CSV records `Review` instead of publishing a combination. Jackpot-only differences do not affect Lucky Pick generation. Personal retired picks and pair rotation are not available to this public automation.

The Power BI model can read `data/lucky_pick.csv` from its raw GitHub URL. Configure a Power BI dataset refresh after the daily workflow to show updated results and picks in the Service.
