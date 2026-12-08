"""Game context, the splits layer and Alt Ups.

Context (one record per team per game):
  slot     kickoff window in Eastern time (TIMESLOTS below)
  day      Weeknight / Saturday / Sunday (football)
  rest     days since that team's previous game, bucketed
  fav      Favorite / Underdog / Pick'em from the closing spread
  result   Win / Loss

Role (one per player per game), the same definition as cfb_research:
  football    depth rank by usage among teammates at the position that game
              (RB by carries, WR/TE by targets or catches, QB by attempts)
              -> QB1, RB1, RB2, WR1..WR4, TE1, TE2
  basketball  Starter / Bench (ESPN box score flag)

A player's role tonight is his rank over the team's last ROLE_GAMES games.

Alt Ups: given a main line, how often and by how much the player clears it:
hit rate at each rung above the line with its fair price, the average and
best margin when he clears, and how often he clears by 25% and 50%.
"""
from __future__ import annotations

import math
import os
import statistics
from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
ROLE_GAMES = int(os.environ.get("ROLE_GAMES", "3"))

# Kickoff windows in Eastern time: (label, start "HH:MM"), checked in order.
# Override with TIMESLOTS_FOOTBALL / TIMESLOTS_BASKETBALL, e.g.
# "Noon=11:00,Afternoon=15:00,Prime=19:00,After dark=22:00".
TIMESLOTS = {
    "football": [("Early", "00:00"), ("Noon", "11:00"), ("Afternoon", "15:00"),
                 ("Prime", "19:00"), ("After dark", "22:00")],
    "basketball": [("Matinee", "00:00"), ("Evening", "18:00"), ("Late", "21:30")],
}
for _sport in TIMESLOTS:
    _raw = os.environ.get(f"TIMESLOTS_{_sport.upper()}", "")
    if _raw:
        TIMESLOTS[_sport] = [(k.strip(), v.strip()) for k, _, v in
                             (x.partition("=") for x in _raw.split(",")) if v]

USAGE = {"QB": ("pass_att",), "RB": ("rush_att",), "WR": ("tgt", "rec"), "TE": ("tgt", "rec")}
POS_MAP = {"FB": "RB", "HB": "RB", "PK": "K", "K": "K", "P": "P", "QB": "QB", "RB": "RB",
           "WR": "WR", "TE": "TE"}


def when(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(ET)


def timeslot(sport: str, iso: str) -> str:
    t = when(iso).strftime("%H:%M")
    label = TIMESLOTS[sport][0][0]
    for name, start in TIMESLOTS[sport]:
        if t >= start:
            label = name
    return label


def day_type(iso: str) -> str:
    wd = when(iso).weekday()
    return {5: "Saturday", 6: "Sunday"}.get(wd, "Weeknight")


def rest_bucket(sport: str, days: int | None) -> str:
    if days is None:
        return "Opener"
    if sport == "basketball":
        return "Back-to-back" if days <= 1 else "1 day rest" if days == 2 else "2+ days rest"
    return "Short week" if days < 6 else "Normal week" if days <= 8 else "Extra rest"


def days_between(a_iso: str, b_iso: str) -> int:
    return (when(a_iso).date() - when(b_iso).date()).days


def fav_bucket(spread_for_team: float | None) -> str | None:
    if spread_for_team is None:
        return None
    return "Favorite" if spread_for_team < 0 else "Underdog" if spread_for_team > 0 else "Pick'em"


def team_spread(line: dict | None, home: bool) -> float | None:
    sp = (line or {}).get("spread")
    return None if sp is None else (sp if home else -sp)


def usage(stats: dict, pos: str) -> float:
    for k in USAGE.get(pos, ()):
        if stats.get(k):
            return stats[k]
    return 0.0


# ---------------------------------------------------------------- alt ups
def american(p: float) -> int | None:
    """Fair American odds for a probability."""
    if p <= 0 or p >= 1:
        return None
    return round(-100 * p / (1 - p)) if p >= 0.5 else round(100 * (1 - p) / p)


def main_line(values: list[float]) -> float:
    """Stand-in for the book's main line when there is no odds feed: the
    recent median moved to the .5 at or just below it (17 -> 16.5, 17.3 -> 17.5)."""
    return max(0.5, math.ceil(statistics.median(values)) - 0.5)


def alt_ups(values: list[float], line: float, step: float, rungs: int = 5) -> dict:
    """How often and by how much a player clears `line`, newest games first."""
    n = len(values)
    over = [v - line for v in values if v > line]
    ladder = []
    for i in range(rungs + 1):
        ln = round(line + i * step, 1)
        k = sum(v > ln for v in values)
        ladder.append({"line": ln, "k": k, "n": n, "pct": round(k / n, 3) if n else 0,
                       "fair": american(k / n) if n else None})
    return {
        "line": line, "n": n,
        "ladder": ladder,
        "over": {"k": len(over), "avg_margin": round(sum(over) / len(over), 1) if over else 0,
                 "median_margin": round(statistics.median(over), 1) if over else 0,
                 "best": round(max(values), 1) if values else 0},
        "plus25": {"k": sum(v >= line * 1.25 for v in values), "n": n},
        "plus50": {"k": sum(v >= line * 1.5 for v in values), "n": n},
    }


# ---------------------------------------------------------------- splits
GROUPS = ("Venue", "Timeslot", "Day", "Rest", "Spread", "Result", "Role", "Opp defense", "Season")


def splits(rows: list[dict], tonight: dict, sport: str) -> list[dict]:
    """rows: [{"hit": bool|None, "value": float, "ctx": {group: bucket}}] newest first.
    Returns groups of buckets with hit rate and average, tonight's bucket flagged."""
    out = []
    for group in GROUPS:
        if sport == "basketball" and group == "Day":
            continue
        buckets: dict[str, list] = defaultdict(list)
        for r in rows:
            b = r["ctx"].get(group)
            if b:
                buckets[b].append(r)
        if len(buckets) < 2 and group != "Role":
            continue
        items = []
        for name, rs in buckets.items():
            graded = [r["hit"] for r in rs if r["hit"] is not None]
            items.append({"label": name, "k": sum(graded), "n": len(graded),
                          "avg": round(sum(r["value"] for r in rs) / len(rs), 1),
                          "tonight": tonight.get(group) == name})
        items.sort(key=lambda x: (not x["tonight"], -x["n"]))
        out.append({"group": group, "buckets": items})
    return out
