"""ESPN public JSON: schedules, upcoming games and finished box scores.

Every finished game becomes one compact record:

    {"gid", "date", "league", "home": {...}, "away": {...},
     "line": {"spread", "total", "home_ml", "away_ml"} | None,
     "players": [{"id", "name", "short", "pos", "team_id", "stats": {...}}]}

Finished games never change, so they are cached on disk (DATA_DIR) and only
fetched once.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

LEAGUES = {
    "ncaaf": {"sport": "football", "path": "college-football", "name": "College Football"},
    "nfl": {"sport": "football", "path": "nfl", "name": "NFL"},
    "nba": {"sport": "basketball", "path": "nba", "name": "NBA"},
}
BASE = "https://site.api.espn.com/apis/site/v2/sports/{sport}/{path}"
DATA_DIR = Path(os.environ.get("DATA_DIR", "/tmp/props_lab"))

session = requests.Session()
session.headers["User-Agent"] = "props-lab"


def url(league: str, tail: str) -> str:
    lg = LEAGUES[league]
    return BASE.format(sport=lg["sport"], path=lg["path"]) + tail


def get(league: str, tail: str, **params) -> dict:
    r = session.get(url(league, tail), params=params, timeout=25)
    r.raise_for_status()
    return r.json()


def num(text) -> float:
    try:
        return float(str(text).replace("+", ""))
    except (TypeError, ValueError):
        return 0.0


def made_att(text) -> tuple[float, float]:
    a, _, b = str(text).partition("-")
    if not _:
        a, _, b = str(text).partition("/")
    return num(a), num(b)


def minutes(text) -> float:
    m, _, s = str(text).partition(":")
    return num(m) + num(s) / 60 if _ else num(m)


def short_name(ath: dict) -> str:
    first, last = ath.get("firstName", ""), ath.get("lastName", "")
    return f"{first[0]}. {last}" if first and last else ath.get("displayName", "?")


# ---------------------------------------------------------------- box scores
def _football(cat: str, s: dict) -> dict:
    if cat == "passing":
        c, a = made_att(s.get("completions/passingAttempts", "0/0"))
        return {"pass_cmp": c, "pass_att": a, "pass_yds": num(s.get("passingYards")),
                "pass_td": num(s.get("passingTouchdowns")), "pass_int": num(s.get("interceptions"))}
    if cat == "rushing":
        return {"rush_att": num(s.get("rushingAttempts")), "rush_yds": num(s.get("rushingYards")),
                "rush_td": num(s.get("rushingTouchdowns")), "rush_long": num(s.get("longRushing"))}
    if cat == "receiving":
        return {"rec": num(s.get("receptions")), "rec_yds": num(s.get("receivingYards")),
                "rec_td": num(s.get("receivingTouchdowns")), "rec_long": num(s.get("longReception")),
                "tgt": num(s.get("receivingTargets"))}
    if cat == "kicking":
        fg, fga = made_att(s.get("fieldGoalsMade/fieldGoalAttempts", "0/0"))
        xp, xpa = made_att(s.get("extraPointsMade/extraPointAttempts", "0/0"))
        return {"fg": fg, "fga": fga, "xp": xp, "xpa": xpa}
    return {}


def _basketball(s: dict) -> dict:
    fg, fga = made_att(s.get("fieldGoalsMade-fieldGoalsAttempted"))
    tp, tpa = made_att(s.get("threePointFieldGoalsMade-threePointFieldGoalsAttempted"))
    ft, fta = made_att(s.get("freeThrowsMade-freeThrowsAttempted"))
    return {"min": round(minutes(s.get("minutes")), 1), "pts": num(s.get("points")),
            "reb": num(s.get("rebounds")), "ast": num(s.get("assists")),
            "stl": num(s.get("steals")), "blk": num(s.get("blocks")),
            "tov": num(s.get("turnovers")), "fg": fg, "fga": fga, "tpm": tp, "tpa": tpa,
            "ft": ft, "fta": fta}


def _team(c: dict) -> dict:
    t = c.get("team", {})
    score = c.get("score")
    if isinstance(score, dict):
        score = score.get("value", score.get("displayValue"))
    return {"id": str(t.get("id", "")), "abbr": t.get("abbreviation", ""),
            "name": t.get("shortDisplayName") or t.get("displayName", ""),
            "logo": (t.get("logos") or [{}])[0].get("href") or t.get("logo", ""),
            "score": num(score) if score not in (None, "") else None}


def _line(odds: list | None) -> dict | None:
    """Closing line from ESPN's pickcenter/odds. spread is from the home side."""
    if not odds:
        return None
    o = odds[0]
    if o.get("spread") is None and o.get("overUnder") is None:
        return None
    return {"spread": o.get("spread"), "total": o.get("overUnder"),
            "home_ml": (o.get("homeTeamOdds") or {}).get("moneyLine"),
            "away_ml": (o.get("awayTeamOdds") or {}).get("moneyLine"),
            "book": (o.get("provider") or {}).get("name", "")}


def parse_summary(league: str, gid: str, summary: dict) -> dict:
    sport = LEAGUES[league]["sport"]
    comp = summary["header"]["competitions"][0]
    sides = {c["homeAway"]: _team(c) for c in comp["competitors"]}
    players: dict[str, dict] = {}
    for team in summary.get("boxscore", {}).get("players", []):
        team_id = str(team.get("team", {}).get("id", ""))
        for cat in team.get("statistics", []):
            keys = cat.get("keys", [])
            for row in cat.get("athletes", []):
                ath = row.get("athlete", {})
                pid = str(ath.get("id", ""))
                stats = row.get("stats") or []
                if not pid or not stats or row.get("didNotPlay"):
                    continue
                if ath.get("displayName", "").strip().lower() in ("", "team"):
                    continue
                s = dict(zip(keys, stats))
                line = _basketball(s) if sport == "basketball" else _football(cat.get("name", ""), s)
                if not line:
                    continue
                p = players.setdefault(pid, {
                    "id": pid, "name": ath.get("displayName", "?"),
                    "short": ath.get("shortName") or short_name(ath),
                    "pos": (ath.get("position") or {}).get("abbreviation", ""),
                    "team_id": team_id, "stats": {}})
                p["stats"].update(line)
                if sport == "basketball" and row.get("starter") is not None:
                    p["starter"] = bool(row.get("starter"))
    if sport == "basketball":
        # Basketball players who logged no minutes are not a game played.
        players = {k: p for k, p in players.items() if p["stats"].get("min", 0) > 0}
    return {"gid": gid, "league": league, "date": comp.get("date", ""),
            "home": sides.get("home", {}), "away": sides.get("away", {}),
            "line": _line(summary.get("pickcenter")), "players": list(players.values())}


# ---------------------------------------------------------------- rosters
def parse_roster(data: dict) -> dict[str, str]:
    """athlete id -> position abbreviation. Football rosters come grouped
    (offense/defense/special teams); basketball rosters are a flat list."""
    out = {}
    for a in data.get("athletes", []):
        for item in a.get("items", [a]):
            pos = (item.get("position") or {}).get("abbreviation")
            if item.get("id") and pos:
                out[str(item["id"])] = pos
    return out


def team_roster(league: str, team_id: str) -> dict[str, str]:
    return parse_roster(get(league, f"/teams/{team_id}/roster"))


# ---------------------------------------------------------------- schedules
def team_schedule(league: str, team_id: str, season: int | None = None) -> tuple[list[str], int | None]:
    """Finished game ids for a team, and the season year ESPN reports."""
    params = {"season": season} if season else {}
    data = get(league, f"/teams/{team_id}/schedule", **params)
    done = []
    for ev in data.get("events", []):
        st = ev["competitions"][0].get("status", {}).get("type", {})
        if st.get("state") == "post" and st.get("completed", True):
            done.append(str(ev["id"]))
    return done, (data.get("season") or {}).get("year")


def upcoming(league: str, days: int) -> list[dict]:
    """Games that have not started yet, from today through `days` ahead."""
    today = datetime.now(timezone.utc).date()
    end = today + timedelta(days=days)
    params = {"dates": f"{today:%Y%m%d}-{end:%Y%m%d}", "limit": 500}
    if league == "ncaaf":
        params["groups"] = 80  # FBS
    try:
        events = get(league, "/scoreboard", **params).get("events", [])
    except requests.HTTPError as e:
        # ESPN started rejecting date ranges for some leagues (400 "Failed to
        # get events endpoint", seen for NFL Dec 2026); ask one day at a time.
        if e.response is None or e.response.status_code != 400:
            raise
        events, seen = [], set()
        for i in range(days + 1):
            day = {**params, "dates": f"{today + timedelta(days=i):%Y%m%d}"}
            for ev in get(league, "/scoreboard", **day).get("events", []):
                if ev["id"] not in seen:
                    seen.add(ev["id"])
                    events.append(ev)
    games = []
    for ev in events:
        comp = ev["competitions"][0]
        if ev["status"]["type"]["state"] != "pre":
            continue
        sides = {c["homeAway"]: _team(c) for c in comp["competitors"]}
        games.append({"gid": str(ev["id"]), "date": ev["date"], "name": ev.get("shortName", ""),
                      "home": sides.get("home", {}), "away": sides.get("away", {}),
                      "line": _line(comp.get("odds"))})
    return games


# ---------------------------------------------------------------- cache
def cached_game(league: str, gid: str) -> dict | None:
    path = DATA_DIR / league / f"{gid}.json"
    if path.exists():
        try:
            return json.loads(path.read_text())
        except ValueError:
            path.unlink(missing_ok=True)
    return None


def fetch_game(league: str, gid: str) -> dict:
    game = cached_game(league, gid)
    if game is None:
        game = parse_summary(league, gid, get(league, "/summary", event=gid))
        path = DATA_DIR / league / f"{gid}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(game, separators=(",", ":")))
    return game
