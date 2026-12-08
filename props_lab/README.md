# Prop Lab

Player and team prop trends for college football, the NFL and the NBA:
"Over 49.5 rush yards hit in 9 of the last 10 games, 2 of 2 vs this opponent,
5 of 6 at home". Built from the feature teardown in [TEARDOWN.md](TEARDOWN.md).

- **Player trends**: every player in this week's games, every market, scored
  on recent form (best window of the last 3 to 20 games), head to head and
  home/away split, plus the opponent's defensive rank for that stat.
- **Team trends**: win, cover the spread and game over/under, against
  ESPN's closing lines.
- **Cheatsheet**: props that hit in 100% of recent games.
- **Detail panel**: hit-rate tiles, last-20 chart against the line, averages,
  defense signal, sportsbook price comparison (with an odds key), full game
  log with All / Last 10 / Head to head / Home-Away filters.
- **My Picks**: a slip kept in the browser, with combined odds when every leg
  is priced.

Data: ESPN's public scoreboard, team schedule and game summary JSON (this
season and last). Box scores are cached on disk so each game is read once.
No keys needed.

## Lines

Without a sportsbook feed, each market has a ladder of alt lines (Points 4.5,
7, 9.5, …) and the app keeps the most demanding rung that still clears the
hit-rate bar: the highest Over, the lowest Under. Set `ODDS_API_KEY` (from
the-odds-api.com) to use real book lines and prices instead; cards then show
the best price, every book, and an "edge" (model hit chance minus the
price's implied chance). Each refresh costs that service credits, about one
per market per game: narrow with `ODDS_MARKETS` and `ODDS_DAYS`.

## Run

    cd props_lab && pip install -r requirements.txt && python app.py
    # http://localhost:8080

Tests: `cd props_lab && python -m unittest discover tests`

## Deploy on Railway

New service from this repo, then **Variables** → `APP=props_lab` (the root
`start.py` launches it), **Networking** → **Generate Domain**. Optional:
attach a volume and set `DATA_DIR` to it so the box-score cache survives
redeploys (otherwise the first load after a deploy re-reads every game,
a few minutes per league).

| Variable | Default | |
|---|---|---|
| `LEAGUES` | `ncaaf,nfl,nba` | which leagues to build |
| `DAYS_AHEAD` | `ncaaf=7,nfl=7,nba=1` | upcoming window per league |
| `SEASONS_BACK` | `1` | earlier seasons in game logs |
| `REFRESH_MIN` | `30` | minutes between refreshes |
| `MIN_RATE` / `MIN_GAMES` | `0.7` / `3` | bar for a card |
| `DATA_DIR` | `/tmp/props_lab` | box-score cache |
| `ODDS_API_KEY` | – | real lines and prices |

## Known limits

- Football box scores only list players who recorded a stat, so a receiver
  shut out with zero catches has no row for that game. Overs on low-volume
  players read a little high.
- Football positions are inferred from stat lines (ESPN's college box scores
  carry none), so TEs show as WR.
- Opponent defensive rank is among the teams in the logged games, mostly this
  week's teams, not the whole league.
- No injuries, lineups or weather; no 1st-quarter markets (they need
  play-by-play).
- Research only: past hit rates do not predict results.
