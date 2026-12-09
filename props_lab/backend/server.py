"""Prop Lab: player and team prop trends from ESPN box scores.

Every REFRESH_MIN minutes, for each league in LEAGUES:
  1. read upcoming games from ESPN's scoreboard,
  2. read every playing team's schedule (this season and SEASONS_BACK before),
  3. fetch any finished box score not yet cached on disk,
  4. rebuild hit-rate trends (trend_engine.py), with real lines if ODDS_API_KEY is set.

Serves web/index.html and a small JSON API. No API keys needed.

Environment variables (all optional):
  PORT            set by Railway
  LEAGUES         comma list of ncaaf,nfl,nba (default: nfl)
  REFRESH_MIN     minutes between refreshes (default 30)
  DAYS_AHEAD      upcoming window per league, e.g. "ncaaf=7,nfl=7,nba=1"
  SEASONS_BACK    previous seasons to include in game logs (default 1)
  MIN_RATE        recent hit rate needed for a card (default 0.7)
  MIN_GAMES       smallest recent window (default 3)
  DATA_DIR        box-score cache (default /tmp/props_lab; mount a volume to keep it)
  ODDS_API_KEY    The Odds API key for real player-prop lines (optional)
  ROLE_GAMES      games used to set a player's role tonight (default 3)
  TIMESLOTS_FOOTBALL / TIMESLOTS_BASKETBALL   kickoff windows in ET, e.g.
                  "Noon=11:00,Afternoon=15:00,Prime=19:00,After dark=22:00"
  PROJECT_LEAGUES leagues with the projections model (default nfl)
"""
from __future__ import annotations

import json
import os
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import espn_client as espn
import espn_lines
import pick_check
import odds_client as odds
import projections as pj
import trend_engine as trends

HERE = Path(__file__).parent
LEAGUES = [x.strip() for x in os.environ.get("LEAGUES", "nfl").split(",") if x.strip() in espn.LEAGUES]
REFRESH_MIN = float(os.environ.get("REFRESH_MIN", "30"))
SEASONS_BACK = int(os.environ.get("SEASONS_BACK", "1"))
DAYS = {"ncaaf": 7, "nfl": 7, "nba": 1}
for part in os.environ.get("DAYS_AHEAD", "").split(","):
    k, _, v = part.partition("=")
    if k.strip() in DAYS and v.strip().isdigit():
        DAYS[k.strip()] = int(v)

lock = threading.Lock()
state: dict[str, dict] = {lg: {"model": None, "player": [], "team": [], "alt": [], "proj": [], "updated": 0,
                               "error": None, "loading": True, "games": 0, "projector": None, "report": None,
                               "ledger": None} for lg in LEAGUES}
DATA_DIR = os.environ.get("DATA_DIR", "/tmp/props_lab")


def team_games(league: str, team_id: str) -> tuple[list[str], str]:
    """Finished game ids for a team over the seasons we keep, and this season's first date marker."""
    ids, year = espn.team_schedule(league, team_id)
    for back in range(1, SEASONS_BACK + 1):
        if year:
            try:
                ids += espn.team_schedule(league, team_id, year - back)[0]
            except Exception as exc:
                print(f"{league} team {team_id} season {year - back}: {exc}", flush=True)
    return ids, str(year or "")


def refresh(league: str) -> None:
    t0 = time.time()
    sport = espn.LEAGUES[league]["sport"]
    upcoming = espn.upcoming(league, DAYS[league])
    teams = {g[s]["id"] for g in upcoming for s in ("home", "away") if g[s].get("id")}
    gids: set[str] = set()
    with ThreadPoolExecutor(8) as pool:
        for ids, _year in pool.map(lambda t: _safe(team_games, league, t), teams):
            gids.update(ids)
        games = [g for g in pool.map(lambda gid: _safe(espn.fetch_game, league, gid), sorted(gids)) if g]
        positions: dict[str, str] = {}
        if sport == "football":  # real positions (TE vs WR, K) from current rosters
            for r in pool.map(lambda t: _safe(espn.team_roster, league, t), teams):
                positions.update(r or {})
    season_start = _season_start(league, games)
    model = trends.League(league, sport, games, upcoming, season_start, positions)
    book, closing, lines_now = lines(league, sport, model, upcoming, season_start)
    player, team, alt = model.player_trends(book), model.team_trends(), model.alt_board(book)
    proj, projector, ledger = [], None, None
    if league in pj.PROJECT_LEAGUES:
        projector, proj, ledger = project(league, model, book, closing)
    check = pick_check.board(model, projector, lines_now, season_start, proj)
    check_bt = pick_check.backtest(model, projector, closing, season_start)
    check_ledger = pick_ledger(league, model, check)
    with lock:
        state[league].update(check=check, check_bt=check_bt, check_ledger=check_ledger, model=model, player=player, team=team, alt=alt, proj=proj, updated=time.time(),
                             error=None, loading=False, games=len(games), upcoming=upcoming,
                             projector=projector, report=projector.report if projector else None,
                             ledger=ledger.summary() if ledger else None)
    n_lines = sum(len(m) for p in book.values() for m in p.values()) // 2
    print(f"{league}: {n_lines} book lines, {len(closing)} past games with lines, {len(upcoming)} upcoming, {len(games)} games, {len(player)} player + "
          f"{len(team)} team trends, {len(alt)} alt ups, {len(proj)} projections in {time.time() - t0:.0f}s",
          flush=True)


def lines(league: str, sport: str, model, upcoming: list[dict], season_start: str) -> tuple[dict, dict, dict]:
    """Tonight's book (ESPN/DraftKings lines merged with The Odds API when set) and
    closing lines for this season's finished games (for the real-line backtest)."""
    espn_now, closing = {}, {}
    if espn_lines.ENABLED and sport == "football":
        finished = [g["gid"] for g in model.games if g["date"][:10] >= season_start]
        with ThreadPoolExecutor(8) as pool:
            for g, d in zip(upcoming, pool.map(lambda g: _safe(espn_lines.fetch, league, g["gid"]), upcoming)):
                if d:
                    espn_now[g["gid"]] = d
            if league in pj.PROJECT_LEAGUES:
                for gid, d in zip(finished, pool.map(lambda gid: _safe(espn_lines.closing, league, gid), finished)):
                    if d:
                        closing[gid] = d
    book = espn_lines.book(espn_now, model.people, trends.norm)
    return espn_lines.merge(book, odds.lines(league, sport)), closing, espn_now


def pick_ledger(league: str, model, check: list[dict]) -> dict:
    """Save tonight's Play/Lean picks before kickoff; grade finished ones."""
    ledger = pick_check.Ledger(league, DATA_DIR)
    known = {g["gid"] for g in model.games}
    final_by = time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(time.time() - 8 * 3600))
    extra = [g for g in (_safe(espn.fetch_game, league, gid)
                         for gid in ledger.pending_gids(final_by) - known) if g]
    ledger.grade(model, extra)
    ledger.record(check, time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime()))
    ledger.save()
    return ledger.summary()


def project(league: str, model, book, closing=None):
    """Projections board, reusing the fitted model while the set of finished games is unchanged."""
    with lock:
        old = state[league].get("projector")
    gids = frozenset(g["gid"] for g in model.games)
    if old is not None and getattr(old, "gids", None) == gids:
        old.lg = model                          # same history: only tonight's slate changed
        projector = old
    else:
        projector = pj.Projector(model)
        projector.gids = gids
        projector.report["book"] = projector.book_backtest(closing or {})
    board = projector.board(book)
    ledger = pj.Ledger(league, DATA_DIR)
    ledger.grade(model)
    ledger.record(board, time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime()))
    ledger.save()
    return projector, board, ledger


def _season_start(league: str, games: list[dict]) -> str:
    """Start of the current season: the latest gap of 90+ days between games."""
    dates = sorted({g["date"][:10] for g in games})
    start = dates[0] if dates else ""
    for a, b in zip(dates, dates[1:]):
        if (time.mktime(time.strptime(b, "%Y-%m-%d")) - time.mktime(time.strptime(a, "%Y-%m-%d"))) > 90 * 86400:
            start = b
    return start


def _safe(fn, *args):
    try:
        return fn(*args)
    except Exception as exc:
        print(f"{fn.__name__}{args}: {exc}", flush=True)
        return ([], "") if fn is team_games else None


def loop() -> None:
    while True:
        for lg in LEAGUES:
            try:
                refresh(lg)
            except Exception as exc:
                traceback.print_exc()
                with lock:
                    state[lg].update(error=str(exc), loading=False)
        time.sleep(REFRESH_MIN * 60)


# ---------------------------------------------------------------- http
def api(path: str, q: dict) -> tuple[int, dict]:
    one = {k: v[0] for k, v in q.items()}
    if path == "/api/leagues":
        with lock:
            return 200, {"leagues": [{"key": lg, "name": espn.LEAGUES[lg]["name"],
                                      "updated": state[lg]["updated"], "loading": state[lg]["loading"],
                                      "error": state[lg]["error"], "games": state[lg]["games"],
                                      "player": len(state[lg]["player"]), "team": len(state[lg]["team"]),
                                      "projections": lg in pj.PROJECT_LEAGUES}
                                     for lg in LEAGUES],
                         "odds": odds.status, "lines": espn_lines.ENABLED, "min_rate": trends.MIN_RATE}
    lg = one.get("league", "")
    if lg not in state:
        return 404, {"error": "unknown league"}
    with lock:
        st = state[lg]
        model = st["model"]
    if path == "/api/trends":
        kind = one.get("kind", "player")
        if kind not in ("player", "team", "alt", "proj", "check"):
            return 400, {"error": "kind must be player, team, alt, proj or check"}
        return 200, {"league": lg, "kind": kind, "updated": st["updated"], "loading": st["loading"],
                     "error": st["error"], "trends": st.get(kind, [])[:int(one.get("limit", 3000))],
                     "ledger": st.get("check_ledger") if kind == "check" else None,
                     "games": [{k: g[k] for k in ("gid", "date", "home", "away", "line")}
                               for g in st.get("upcoming", [])]}
    if path == "/api/model":
        return 200, {"league": lg, "enabled": lg in pj.PROJECT_LEAGUES, "loading": st["loading"],
                     "backtest": st.get("report"), "ledger": st.get("ledger"), "check": st.get("check_bt"),
                     "check_ledger": st.get("check_ledger"),
                     "calibration": getattr(st.get("projector"), "cal", None)}
    if model is None:
        return 503, {"error": "still loading"}
    if path == "/api/player":
        try:
            d = model.player_detail(one["pid"], one["market"], float(one["line"]), one["side"], one.get("gid"))
        except (KeyError, ValueError) as exc:
            return 400, {"error": f"bad request: {exc}"}
        if st.get("projector"):
            d["projection"] = pj.detail(st["projector"], one["pid"], one["market"], one.get("gid"))
        return 200, d
    if path == "/api/team":
        rows = []
        for x in model.team_games.get(one.get("tid", ""), [])[:40]:
            t, o, ln = x["team"], x["opp"], x["g"].get("line") or {}
            sp = ln.get("spread")
            tsp = None if sp is None else (sp if x["side"] == "home" else -sp)
            margin = None if t.get("score") is None else t["score"] - o["score"]
            rows.append({"date": x["g"]["date"][:10], "opp": o.get("abbr"), "home": x["side"] == "home",
                         "opp_id": o.get("id"), "pts": t.get("score"), "opp_pts": o.get("score"),
                         "spread": tsp, "total": ln.get("total"),
                         "cover": None if tsp is None or margin is None or margin + tsp == 0 else margin + tsp > 0})
        return 200, {"rows": rows}
    return 404, {"error": "not found"}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urlparse(self.path)
        if u.path.startswith("/api/"):
            code, body = api(u.path, parse_qs(u.query))
            return self._send(code, "application/json", json.dumps(body, default=str).encode())
        if u.path in ("/", "/index.html"):
            return self._send(200, "text/html; charset=utf-8", (HERE.parent / "web" / "index.html").read_bytes())
        if u.path == "/health":
            return self._send(200, "text/plain", b"ok")
        self._send(404, "text/plain", b"not found")

    def _send(self, code, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    threading.Thread(target=loop, daemon=True).start()
    port = int(os.environ.get("PORT", "8080"))
    print(f"props_lab on :{port} leagues={LEAGUES} odds={'on' if odds.enabled() else 'off'}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
