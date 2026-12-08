"""Optional real player-prop lines and prices from The Odds API.

Off unless ODDS_API_KEY is set. Each call costs credits on that service
(roughly markets x regions per game), so results are cached for
ODDS_CACHE_MIN minutes and only games in the next ODDS_DAYS days are priced.

Returns, per league:  {normalized player name: {market: {(line, side): [{"book", "price"}]}}}
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone

from espn_client import session
from trend_engine import norm

KEY = os.environ.get("ODDS_API_KEY", "").strip()
API = "https://api.the-odds-api.com/v4"
REGIONS = os.environ.get("ODDS_REGIONS", "us")
CACHE_MIN = int(os.environ.get("ODDS_CACHE_MIN", "30"))
DAYS = int(os.environ.get("ODDS_DAYS", "2"))

SPORT = {"ncaaf": "americanfootball_ncaaf", "nfl": "americanfootball_nfl", "nba": "basketball_nba"}
MARKETS = {
    "football": {"player_pass_yds": "pass_yds", "player_pass_attempts": "pass_att",
                 "player_pass_tds": "pass_td", "player_pass_interceptions": "pass_int",
                 "player_rush_yds": "rush_yds", "player_rush_attempts": "rush_att",
                 "player_reception_yds": "rec_yds", "player_receptions": "rec",
                 "player_rush_reception_yds": "rush_rec_yds", "player_anytime_td": "anytime_td"},
    "basketball": {"player_points": "pts", "player_rebounds": "reb", "player_assists": "ast",
                   "player_threes": "tpm", "player_steals": "stl", "player_blocks": "blk",
                   "player_blocks_steals": "stl_blk", "player_points_rebounds": "pr",
                   "player_points_assists": "pa", "player_rebounds_assists": "ra",
                   "player_points_rebounds_assists": "pra", "player_double_double": "dd"},
}
_cache: dict[str, tuple[float, dict]] = {}
status = {"enabled": bool(KEY), "remaining": None, "error": None}


def enabled() -> bool:
    return bool(KEY)


def lines(league: str, sport: str) -> dict:
    if not KEY or league not in SPORT:
        return {}
    hit = _cache.get(league)
    if hit and time.time() - hit[0] < CACHE_MIN * 60:
        return hit[1]
    wanted = os.environ.get("ODDS_MARKETS")
    markets = MARKETS[sport]
    if wanted:
        markets = {k: v for k, v in markets.items() if k in wanted.split(",")}
    out: dict = {}
    try:
        horizon = datetime.now(timezone.utc) + timedelta(days=DAYS)
        r = session.get(f"{API}/sports/{SPORT[league]}/events", params={"apiKey": KEY}, timeout=20)
        r.raise_for_status()
        for ev in r.json():
            start = datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
            if start > horizon:
                continue
            r = session.get(f"{API}/sports/{SPORT[league]}/events/{ev['id']}/odds",
                            params={"apiKey": KEY, "regions": REGIONS, "oddsFormat": "american",
                                    "markets": ",".join(markets)}, timeout=20)
            if r.status_code != 200:
                continue
            status["remaining"] = r.headers.get("x-requests-remaining")
            for bk in r.json().get("bookmakers", []):
                for m in bk.get("markets", []):
                    mk = markets.get(m["key"])
                    if not mk:
                        continue
                    for o in m.get("outcomes", []):
                        who = o.get("description") or ""
                        side = {"over": "over", "under": "under", "yes": "over", "no": "under"}.get(
                            o.get("name", "").lower())
                        if not who or not side:
                            continue
                        line = o.get("point", 0.5)
                        out.setdefault(norm(who), {}).setdefault(mk, {}).setdefault(
                            (float(line), side), []).append({"book": bk["title"], "price": o["price"]})
        status["error"] = None
    except Exception as exc:  # odds are optional: the app keeps working on ladders
        status["error"] = str(exc)
        print(f"odds {league}: {exc}", flush=True)
    _cache[league] = (time.time(), out)
    return out
