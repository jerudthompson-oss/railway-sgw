"""Free player-prop lines: DraftKings main over/under lines as ESPN publishes them.

ESPN's core API lists every DraftKings prop for a game
(/events/{gid}/competitions/{gid}/odds/100/propBets). It gives the line
(opening and current) but no price, so each line is priced at an assumed
ASSUMED_PRICE (-110, the usual main-line juice) and flagged "est": True.
Anytime TD and milestone (alt) props are skipped: they have no line to compare
and their prices vary too much to assume.

Lines for finished games stay published, so their closing line is cached on
disk (DATA_DIR/lines_{league}/{gid}.json) and used to grade the model against
the real book (projections.Projector.book_backtest).

Returns, per game: {athlete id: {market: {"line": close, "open": open}}};
book() turns that into odds_client's shape so the engine treats both alike.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from espn_client import DATA_DIR, LEAGUES, session

CORE = "https://sports.core.api.espn.com/v2/sports/{sport}/leagues/{path}/events/{gid}/competitions/{gid}/odds/{provider}/propBets"
PROVIDER = os.environ.get("LINES_PROVIDER", "100")   # 100 = DraftKings on ESPN
BOOK = "DraftKings"
ASSUMED_PRICE = -110
ENABLED = os.environ.get("ESPN_LINES", "1") != "0"

# ESPN prop type name -> our market key (football main lines only).
MARKETS = {
    "Total Passing Yards (incl. overtime)": "pass_yds",
    "Total Passing Attempts (incl. overtime)": "pass_att",
    "Total Passing Touchdowns (incl. overtime)": "pass_td",
    "Total Passing Interceptions (incl. overtime)": "pass_int",
    "Total Rushing Yards (incl. overtime)": "rush_yds",
    "Total Carries (incl. overtime)": "rush_att",
    "Total Receiving Yards (incl. overtime)": "rec_yds",
    "Total Receptions (incl. overtime)": "rec",
    "Total Rushing Plus Receiving Yards (incl. overtime)": "rush_rec_yds",
}
_ATHLETE = re.compile(r"/athletes/(\d+)")


def parse(items: list[dict]) -> dict[str, dict[str, dict]]:
    """propBets items -> {athlete id: {market: {"line", "open"}}}."""
    out: dict[str, dict[str, dict]] = {}
    for it in items:
        mk = MARKETS.get((it.get("type") or {}).get("name", ""))
        m = _ATHLETE.search((it.get("athlete") or {}).get("$ref", ""))
        cur = ((it.get("current") or {}).get("target") or {}).get("value")
        if not mk or not m or cur is None:
            continue
        opn = ((it.get("open") or {}).get("target") or {}).get("value")
        out.setdefault(m.group(1), {})[mk] = {"line": float(cur), "open": None if opn is None else float(opn)}
    return out


def fetch(league: str, gid: str) -> dict[str, dict[str, dict]]:
    lg = LEAGUES[league]
    url = CORE.format(sport=lg["sport"], path=lg["path"], gid=gid, provider=PROVIDER)
    items, page = [], 1
    while True:
        r = session.get(url, params={"limit": 1000, "page": page}, timeout=25)
        if r.status_code == 404:
            return {}
        r.raise_for_status()
        d = r.json()
        items += d.get("items", [])
        if page >= int(d.get("pageCount") or 1):
            break
        page += 1
    return parse(items)


def _path(league: str, gid: str) -> Path:
    return DATA_DIR / f"lines_{league}" / f"{gid}.json"


def closing(league: str, gid: str) -> dict:
    """Closing lines for a finished game, fetched once and kept on disk."""
    p = _path(league, gid)
    if p.exists():
        try:
            return json.loads(p.read_text())
        except ValueError:
            pass
    data = fetch(league, gid)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, separators=(",", ":")))
    return data


def book(lines_by_game: dict[str, dict], people: dict[str, dict], norm) -> dict:
    """Upcoming games' lines in odds_client's shape:
    {normalized name: {market: {(line, side): [{"book", "price", "est"}]}}}."""
    out: dict = {}
    for by_pid in lines_by_game.values():
        for pid, mks in by_pid.items():
            person = people.get(pid)
            if not person:
                continue
            slot = out.setdefault(norm(person["name"]), {})
            for mk, v in mks.items():
                for side in ("over", "under"):
                    slot.setdefault(mk, {}).setdefault((v["line"], side), []).append(
                        {"book": BOOK, "price": ASSUMED_PRICE, "est": True, "open": v["open"]})
    return out


def merge(a: dict, b: dict) -> dict:
    """Combine two books (same shape). Real prices (Odds API) replace an
    estimated price from the same book at the same line and side."""
    out = {n: {mk: {k: list(v) for k, v in offers.items()} for mk, offers in mks.items()} for n, mks in a.items()}
    for n, mks in b.items():
        for mk, offers in mks.items():
            for k, prices in offers.items():
                cur = out.setdefault(n, {}).setdefault(mk, {}).setdefault(k, [])
                real = {p["book"] for p in prices}
                cur[:] = [p for p in cur if not (p.get("est") and p["book"] in real)] + list(prices)
    return out
