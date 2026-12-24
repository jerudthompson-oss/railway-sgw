# NFL research scripts

    pip install numpy pandas pyarrow scipy statsmodels

Data: github.com/nflverse/nflverse-data releases, all saved in one folder.
For 2020-2026: `injuries_YYYY`, `snap_counts_YYYY`, `stats_player_week_YYYY`; plus `games` and `players` (all .parquet).

## questionable_rb.py: do Questionable lead backs lose work?

Compares lead backs who were Questionable after a Limited/DNP last practice with unlisted
backs: snap share, carries and yards against their own prior games, and against a stand-in
line that ignores the injury. It has no real prop prices, so it cannot show profit.

    python questionable_rb.py path/to/data

## questionable_rb_live.py: the angle at real 2026 lines

Scores Edgehalla's posted live calls (`edgehalla_live_2026.csv`, copied 2026-12-24) by last
practice status, spread and line size, and re-grades them from the box scores.

    python questionable_rb_live.py path/to/data

## Result as of 2026-12-24

- Snap share falls about 4-6 points; outside 2023-25 (where the rule was found) carries and yards do not fall measurably.
- Live rushing-yards unders, all Questionable backs: 9-16 (-33% ROI). Limited/DNP only: 7-8. Full rule with 7+ spread: 1-1.
