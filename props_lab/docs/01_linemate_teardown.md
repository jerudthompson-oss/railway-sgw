# Linemate teardown (Dec 2026)

What the product does, worked out from its public pages
(`linemate.io/`, `/pricing`, `/nfl/trends`, `/ncaaf/trends`, `/nba/trends`,
`/download`). Only publicly visible pages were read; nothing behind login,
no private API calls. This is the spec `props_lab/` is built from. Prop Lab is
its own app with its own name and design; it does not copy Linemate's
branding, logo, text or artwork.

## 1. What it is

A sports-betting **research** app: it does not take bets. It turns box-score
history into "this prop hit in X of the last Y games" cards, then sends you to
a sportsbook through affiliate links. Tagline: "Sports analytics for everyone".
Web plus iOS and Android apps. Claims 900k users and 1M+ betslips.

## 2. Sports and URL structure

| Path | What |
|---|---|
| `/` | redirects to the current sport (`/nfl` in December) |
| `/{sport}` | home: this week's matchups strip, Offers, Cheatsheets ("Props that hit in 100% of games", needs 3+ games) |
| `/{sport}/trends` | the main feed, tabs **Player / Team / Parlay / SGP** |
| `/{sport}/prediction-markets/most-volume?selectedId=…` | Prediction Market Hub (Kalshi, Novig markets) |
| `/pricing`, `/download`, `/terms`, `/privacy`, `/responsible-gambling` | static |

Sports seen in the nav: `nfl`, `ncaaf`, `nba` (others such as MLB/NHL/WNBA/
soccer appear seasonally; "Starting Opponent Pitchers" on the pricing page
implies MLB). `selectedId` format: `{sport}:{sha256 game hash}:{market}:{line}-{venue}`.

The site is a client-rendered single-page app (the HTML shell is empty until
JavaScript runs; meta tags are generic, `theme-color #000`). All data comes
from a JSON API after load.

## 3. The trend card (core unit)

Each card on `/{sport}/trends` → Player:

```
vs RUT                         <- opponent, "vs" = home, "@" = away
Under 31.5 Rush Yards   -125   <- side, line, market, best price
Hit in 6 of last 7 games      86%   <- recent form (window varies per card)
Hit in 1 of last 1 games vs RUT 100% <- head to head
Hit in 5 of last 6 home games  83%  <- venue split matching tonight
```

Note the recent window is **not fixed** (L7, L16, L20, L3…): each card shows
the window that makes the streak look best, capped at 20 games, and minimum 3.
Windows span multiple seasons (CFB game logs went back to 2024).

Markets seen:

- **Football**: Pass Yds, Pass Att, Pass TD, Int, Rush Yds, Rush Att, Rec Yds,
  Receptions, Rush + Rec Yds, 1Q Rec Yds, 1Q Anytime TD, FG Made, XP Made.
- **Basketball**: Points, Rebounds, Assists, 3PTM, Steals, STL+BLK, PTS+REB,
  PTS+AST, REB+AST, PTS+REB+AST, Double Double, 1Q Points/Rebounds/Assists.

## 4. Detail panel (click a card)

- Title: `A. Chiles: Under 31.5 Rush Yards vs RUT`
- **Hit Rates**: Recent Form `86% 6/L7 Games`, Head to Head `100% 1/L1 vs RUT`,
  Home `83% 5/L6 at Home`
- **Stats** table (Per Game / Total toggle): rows Recent Form and Season,
  columns GP plus 4 to 5 related stats (rush yds, att, TD, rec yds)
- **Paid signals** (blurred for free users): Starting Lineup, Injury Report
  ("100% · X of last Y games" when a teammate is out), Opponent Defensive Rank
  ("12th · Positive")
- **My Picks**: add the prop to a slip (count badge)
- **Price Comparison**: the same prop across ~15 books and DFS/prediction apps
  (FanDuel, BetRivers, PrizePicks, Underdog, Sleeper, Kalshi, Polymarket,
  Novig, ProphetX, Dabble, …) each with an affiliate promo
- **Gamelog** with filters All / Last 10 / Head to Head / Home Splits; columns
  Date, Versus, Result (`W · 24-21`), Hit marker, then every stat for the sport
  (football adds red-zone rushes / TDs; basketball adds MIN, FG/3PT/FT splits)

## 5. Pricing / gating

| | Free | Plus (US$14.99/mo or US$59.99/yr) |
|---|---|---|
| Daily player and team trends | yes | yes |
| Daily parlay trends | yes | yes, plus deeper insight on every parlay |
| Props tool, stats and standings, game logs | yes | yes |
| Cheatsheets | yes | yes |
| Every play signal with full analysis | | yes |
| Starting lineups, injury impact, weather, opponent defensive rank, starting pitchers | | yes |
| Advanced search filters, change odds view | | yes |

Revenue = subscriptions + sportsbook affiliate offers on every price row.

## 6. How it works underneath (inferred)

1. **Ingest**: schedules, box scores, play-by-play (for 1Q and red-zone splits),
   injuries, lineups and weather from a sports data provider.
2. **Ingest odds**: player-prop lines and prices from many books (an odds
   aggregator), refreshed through the day.
3. **Evaluate** every (player, market, line, side) for tonight against that
   player's game log: recent windows L3 to L20, head to head vs the opponent,
   home/away split. Keep ones above a hit-rate threshold.
4. **Rank** and serve as cards; Parlay/SGP tabs combine high-rate legs.
5. **Signals** re-run the same hit-rate math on filtered game logs (games where
   teammate X was out, games vs top-10 defenses, wind above 15 mph, …).

## 7. What Prop Lab copies in function, and how

| Feature | Prop Lab |
|---|---|
| Player trend cards with recent / H2H / venue hit rates | yes, same math (`backend/trend_engine.py`) |
| Best-window recent form, min 3 games, multi-season log | yes (current + previous season) |
| Team trends | yes: win, cover the spread, game over/under, from ESPN's closing lines |
| Detail panel: hit rates, stat table, full game log with hit marks and filters | yes |
| Opponent defensive rank signal | yes, free (yards/points allowed per game among teams in the data) |
| My Picks slip with combined odds | yes, stored in the browser |
| Cheatsheet (100% props) | yes, a filter |
| Real sportsbook prop lines and prices | only with a The Odds API key (`ODDS_API_KEY`); without one it uses an alt-line ladder |
| Price comparison across books | yes when the odds key is set (best price shown, all books listed) |
| Injuries / lineups / weather / prediction markets / accounts / paywall | not built |

Data: ESPN's public JSON (scoreboard, team schedule, game summary), the same
source `cfb_live` already uses on Railway. Sports: college football, NFL, NBA.
