# Prop Lab

Player and team prop trends for college football, the NFL and the NBA:
"Over 49.5 rush yards hit in 9 of the last 10 games, 2 of 2 vs this opponent,
5 of 6 at home". The goal: the most trustworthy prop-research app on the
market, with a public track record of its own cards.

## Project map

```
props_lab/
├── README.md                  this file: map, run, deploy
├── Procfile                   Railway entry: python backend/server.py
├── requirements.txt           Python dependencies
├── backend/
│   ├── server.py              HTTP server, JSON API, refresh loop
│   ├── espn_client.py         ESPN schedules, upcoming games, box-score parsing, disk cache
│   ├── trend_engine.py        hit-rate math: windows, H2H, venue, defense rank, roles, team trends, Alt Ups board
│   ├── splits.py              game context (timeslot, rest, spread, role), splits table, Alt Ups math
│   ├── projections.py         outcome distributions, calibrated chances, backtest, live ledger
│   ├── espn_lines.py          free DraftKings lines from ESPN (current + closing)
│   ├── pick_check.py          per-player trend grade of every book line + its backtest
│   └── odds_client.py         optional real lines and prices (The Odds API)
├── web/
│   └── index.html             current front end (cards, filters, detail panel, My Picks)
├── docs/
│   ├── 01_linemate_teardown.md     how the leading competitor works
│   ├── 02_market_research.md       competitors, customer complaints, the gap we fill
│   ├── 03_tools_and_connectors.md  every connector's job, what to add, GitHub stack
│   └── 04_roadmap.md               phases, tasks, who does each
└── tests/
    ├── test_backend.py        parser, math and engine tests
    └── fixtures/              real ESPN game summaries (NBA, college football)
```

## What it does today

- **Player trends**: every player in this week's games, every market, scored
  on recent form (best window of the last 3 to 20 games), head to head and
  home/away split, plus the opponent's defensive rank for that stat.
- **Team trends**: win, cover the spread and game over/under, against
  ESPN's closing lines.
- **Roles and timeslots**: every card shows the player's role tonight
  (football: QB1, RB1/RB2, WR1–WR4, TE1/TE2 by usage over the team's last 3
  games, positions from ESPN rosters; NBA: Starter/Bench), the kickoff window
  (Noon / Afternoon / Prime / After dark in ET; NBA Matinee / Evening / Late),
  rest (short week, back-to-back) and his hit rate in that role and timeslot.
  Filter the board by role and timeslot.
- **Splits layer** (detail panel): hit rate and average for the prop split by
  venue, timeslot, day, rest, favorite/underdog, win/loss, role that game,
  opponent defense tier and season, with tonight's bucket highlighted.
- **Alt Ups**: for players you like, how often and how far they blow past
  their main line over the last 20 games: hit rate and fair price at each rung
  above it, average and best margin when they clear, and how often they clear
  by 25% and 50%. Its own tab ranks tonight's biggest blow-up candidates; the
  main line is the book's when `ODDS_API_KEY` is set, otherwise the recent median.
- **Cheatsheet**: props that hit in 100% of recent games.
- **Detail panel**: hit-rate tiles, last-20 chart against the line, averages,
  defense signal, price comparison (with an odds key), full game log with
  All / Last 10 / Head to head / Home-Away filters.
- **My Picks**: a slip kept in the browser, with combined odds when every leg
  is priced.

Data: ESPN's public scoreboard, schedule and game-summary JSON (this season
and last), cached on disk so each game is read once.

### Lines
Without a sportsbook feed, each market has a ladder of alt lines and the app
keeps the most demanding rung that still clears the hit-rate bar. Set
`ODDS_API_KEY` (the-odds-api.com) for real lines, prices and an "edge" (model
hit chance minus the price's implied chance). Each refresh costs that service
credits: narrow with `ODDS_MARKETS` and `ODDS_DAYS`.

### Pick Check (NFL, the default tab)
`backend/pick_check.py` grades every DraftKings line on that player's own trends at
that exact line: last 10 / last 5 over the line, line vs his L10 median, this venue,
this opponent, the defense and his team's implied total. Net points (over − under)
of 2+ is a pick. QBs and RBs only count games in their current role (fewer than 5 →
Pass). Grades: **Play** (market/side that won in both halves of the 2026 backtest:
receptions over/under, rec yds over, pass TD under), **Lean**, **Pass**, **Fade**
(lost in both halves: rushing overs, pass yds, pass attempts). The Model report
re-runs the record against every closing line on each refresh. As of Dec 8 2026:
Play 1,181 · 59.4% · +159u at −110 (1st half 57.3%, 2nd half 61.3%).

### Free DraftKings lines (football)
`backend/espn_lines.py` reads DraftKings' main over/under player lines from ESPN's
core API (no key). ESPN publishes lines but not prices, so edges assume −110
(shown as `-110*`). Finished games keep their closing line, cached in
`DATA_DIR/lines_<league>/`, and the Model report grades the model against them
("Against real DraftKings lines"). `ESPN_LINES=0` turns this off; real prices from
`ODDS_API_KEY` replace the assumed −110.

With a book line, a projection's mean is blended toward it (`BOOK_W` in
projections.py, per market, picked on the first half of the Sep–Dec 2026 backtest and
checked on the second half). QB and RB volume weights games in the player's current
role (QB1 vs QB2 cameos) more (`ROLE_W`, default 0.25). A ⚠ flag marks a player whose
book line falls outside the model's own 80% range (usually news the model lacks).
Pass Yards still loses against real lines even blended: don't bet it off the model.

### Projections (NFL, NBA)
For each player and market tonight: projected mean, 80% range, calibrated chance over and under the line
and every alt rung, and the fair price. Mean = recency-weighted volume (attempts, targets, minutes) x
efficiency pulled toward the position rate x what the opponent allows x a game-environment multiplier
(spread, total, back-to-back) fitted on history; shape is negative binomial with a fitted size per market;
chances are recalibrated (Platt) on past games. Everything is walk-forward: a projection only sees earlier
games. **Model report** grades the newest 40% of history against the hit-rate method. A ledger in DATA_DIR
saves each pre-game projection and grades it after the game. `PROJECT_LEAGUES` (default `nfl`).

## Run

    cd props_lab && pip install -r requirements.txt && python backend/server.py
    # http://localhost:8080

Tests: `cd props_lab && python -m unittest discover tests`

## Deploy on Railway

New service from this repo → **Variables** `APP=props_lab` (the repo's root
`start.py` launches it) → **Networking** → **Generate Domain**. Optional:
attach a volume and set `DATA_DIR` to it so the box-score cache survives
redeploys.

| Variable | Default | |
|---|---|---|
| `LEAGUES` | `nfl` | which leagues to build (one sport at a time; add `ncaaf`, `nba` later) |
| `DAYS_AHEAD` | `ncaaf=7,nfl=7,nba=1` | upcoming window per league |
| `SEASONS_BACK` | `1` | earlier seasons in game logs |
| `REFRESH_MIN` | `30` | minutes between refreshes |
| `MIN_RATE` / `MIN_GAMES` | `0.7` / `3` | bar for a card |
| `DATA_DIR` | `/tmp/props_lab` | box-score cache |
| `ODDS_API_KEY` | – | real lines and prices |
| `ROLE_GAMES` | `3` | games used to set tonight's role |
| `TIMESLOTS_FOOTBALL` | `Early=00:00,Noon=11:00,Afternoon=15:00,Prime=19:00,After dark=22:00` | kickoff windows, ET |
| `TIMESLOTS_BASKETBALL` | `Matinee=00:00,Evening=18:00,Late=21:30` | tip-off windows, ET |

## Known limits

- Football box scores only list players who recorded a stat, so a shut-out
  receiver has no row that game; overs on low-volume players read a little high.
- Positions come from current ESPN rosters; players no longer on a roster
  fall back to positions inferred from stat lines.
- A game's role is its usage rank among teammates *in the box score*, so a
  back who did not record a stat is not ranked that game.
- Opponent-defense tiers in the splits use this season's ranks for past games
  too (a small look-ahead).
- Opponent defensive rank is among teams in the logged games, not the league.
- No injuries, lineups, weather or quarter markets yet (see the roadmap).
- Research only: past hit rates do not predict results.
