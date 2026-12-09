"""Hit-rate engine. Pure functions over cached game records (no network).

A trend is one (player, market, line, side) for an upcoming game, scored on
the player's game log three ways, the same three the cards show:

  recent  - best window of the last 3..20 games ("hit in 9 of last 10")
  h2h     - every logged game against tonight's opponent
  venue   - the last 20 home (or away) games, matching tonight

Lines come from a sportsbook feed when one is configured (odds_client.py). Without
one, each market has a ladder of alt lines; the engine keeps the most
demanding rung that still clears the hit-rate bar (the highest Over, the
lowest Under), so cards are not padded with trivial lines like Over 0.5.
"""
from __future__ import annotations

import os
import statistics
from collections import Counter, defaultdict

import splits as sp

MIN_RATE = float(os.environ.get("MIN_RATE", "0.7"))   # recent hit rate to make a card
MIN_GAMES = int(os.environ.get("MIN_GAMES", "3"))     # smallest recent window
MAX_WINDOW = 20
WINDOWS = (5, 10, 15, 20)


def r5(x: float) -> float:
    return round(x * 2) / 2


def _v(*keys):
    return lambda s: sum(s.get(k, 0) for k in keys)


def _dd(s):
    return float(sum(1 for k in ("pts", "reb", "ast", "stl", "blk") if s.get(k, 0) >= 10) >= 2)


def rng(a, b, step):
    out, x = [], a
    while x <= b:
        out.append(x)
        x += step
    return out


# key: (label, value fn, ladder, eligibility (stat, minimum per-game average), positions or None)
MARKETS = {
    "football": {
        "pass_yds": ("Pass Yards", _v("pass_yds"), rng(149.5, 349.5, 25), ("pass_att", 12), {"QB"}),
        "pass_att": ("Pass Attempts", _v("pass_att"), rng(19.5, 44.5, 5), ("pass_att", 12), {"QB"}),
        "pass_td": ("Pass TD", _v("pass_td"), [0.5, 1.5, 2.5, 3.5], ("pass_att", 12), {"QB"}),
        "pass_int": ("Interceptions", _v("pass_int"), [0.5, 1.5], ("pass_att", 12), {"QB"}),
        "rush_yds": ("Rush Yards", _v("rush_yds"), rng(9.5, 129.5, 10), ("rush_att", 4), None),
        "rush_att": ("Rush Attempts", _v("rush_att"), rng(4.5, 24.5, 2.5), ("rush_att", 4), None),
        "rec_yds": ("Rec Yards", _v("rec_yds"), rng(9.5, 119.5, 10), ("rec", 1.5), None),
        "rec": ("Receptions", _v("rec"), rng(1.5, 9.5, 1), ("rec", 1.5), None),
        "rush_rec_yds": ("Rush + Rec Yards", _v("rush_yds", "rec_yds"), rng(19.5, 159.5, 10),
                         ("rush_att", 6), {"RB"}),
        "anytime_td": ("Anytime TD", _v("rush_td", "rec_td"), [0.5, 1.5], ("rec", 0), {"RB", "WR", "TE"}),
        "fg": ("FG Made", _v("fg"), [0.5, 1.5, 2.5], ("fga", 0.5), {"K"}),
        "xp": ("XP Made", _v("xp"), rng(1.5, 6.5, 1), ("xpa", 1), {"K"}),
    },
    "basketball": {
        "pts": ("Points", _v("pts"), rng(4.5, 39.5, 2.5), ("min", 12), None),
        "reb": ("Rebounds", _v("reb"), rng(1.5, 14.5, 1), ("min", 12), None),
        "ast": ("Assists", _v("ast"), rng(1.5, 12.5, 1), ("min", 12), None),
        "tpm": ("3PT Made", _v("tpm"), [0.5, 1.5, 2.5, 3.5, 4.5, 5.5], ("tpa", 2), None),
        "stl": ("Steals", _v("stl"), [0.5, 1.5, 2.5], ("min", 20), None),
        "blk": ("Blocks", _v("blk"), [0.5, 1.5, 2.5], ("min", 20), None),
        "stl_blk": ("STL+BLK", _v("stl", "blk"), [0.5, 1.5, 2.5, 3.5], ("min", 20), None),
        "pr": ("PTS+REB", _v("pts", "reb"), rng(9.5, 49.5, 2.5), ("min", 15), None),
        "pa": ("PTS+AST", _v("pts", "ast"), rng(9.5, 49.5, 2.5), ("min", 15), None),
        "ra": ("REB+AST", _v("reb", "ast"), rng(4.5, 24.5, 1), ("min", 15), None),
        "pra": ("PTS+REB+AST", _v("pts", "reb", "ast"), rng(9.5, 59.5, 2.5), ("min", 15), None),
        "dd": ("Double Double", _dd, [0.5], ("min", 24), None),
    },
}
# Columns the detail panel's game log shows, per sport.
LOG_COLUMNS = {
    "football": [("pass_cmp", "CMP"), ("pass_att", "ATT"), ("pass_yds", "PASS YDS"), ("pass_td", "PASS TD"),
                 ("pass_int", "INT"), ("rush_att", "RUSH ATT"), ("rush_yds", "RUSH YDS"),
                 ("rush_td", "RUSH TD"), ("rec", "REC"), ("rec_yds", "REC YDS"), ("rec_td", "REC TD"),
                 ("fg", "FG"), ("xp", "XP")],
    "basketball": [("min", "MIN"), ("pts", "PTS"), ("reb", "REB"), ("ast", "AST"), ("tpm", "3PM"),
                   ("stl", "STL"), ("blk", "BLK"), ("tov", "TO"), ("fg", "FGM"), ("fga", "FGA"),
                   ("ft", "FTM"), ("fta", "FTA")],
}


def shrunk(k: int, n: int) -> float:
    """Hit rate pulled toward 50% for small samples (2 hits + 2 misses prior),
    so 9 of 10 outranks 5 of 5."""
    return (k + 2) / (n + 4)


def hits(values: list[float], line: float, side: str) -> list[bool | None]:
    """True/False per game; None for a push on a whole-number line."""
    out = []
    for v in values:
        if v == line:
            out.append(None)
        else:
            out.append(v > line if side == "over" else v < line)
    return out


def rate(h: list[bool | None]) -> tuple[int, int]:
    graded = [x for x in h if x is not None]
    return sum(graded), len(graded)


def best_window(h: list[bool | None]) -> tuple[int, int]:
    """The recent window (newest first) that best supports the trend."""
    best, best_kn = -1.0, (0, 0)
    sizes = sorted({w for w in WINDOWS if w <= len(h)} | ({len(h)} if len(h) < max(WINDOWS) else set()))
    for w in sizes:
        k, n = rate(h[:w])
        if n < MIN_GAMES:
            continue
        s = shrunk(k, n)
        if s > best:
            best, best_kn = s, (k, n)
    return best_kn


def american_to_prob(odds) -> float | None:
    if odds in (None, ""):
        return None
    o = float(odds)
    return 100 / (o + 100) if o > 0 else -o / (-o + 100)


# ---------------------------------------------------------------- league model
class League:
    """Everything the API needs for one league, rebuilt on each refresh."""

    def __init__(self, key: str, sport: str, games: list[dict], upcoming: list[dict],
                 season_start: str = "", positions: dict[str, str] | None = None):
        self.key, self.sport = key, sport
        self.roster_pos = positions or {}
        self.markets = MARKETS[sport]
        self.games = sorted({g["gid"]: g for g in games}.values(), key=lambda g: g["date"], reverse=True)
        self.upcoming = upcoming
        self.season_start = season_start
        self.logs: dict[str, list[dict]] = defaultdict(list)   # player id -> entries, newest first
        self.people: dict[str, dict] = {}
        self.team_games: dict[str, list[dict]] = defaultdict(list)
        self._index: dict[tuple, dict] = {}
        for g in self.games:
            for side, other in (("home", "away"), ("away", "home")):
                t = g[side]
                if t.get("id"):
                    self.team_games[t["id"]].append({"g": g, "side": side, "team": t, "opp": g[other]})
            for p in g["players"]:
                side = "home" if p["team_id"] == g["home"].get("id") else "away"
                opp = g["away" if side == "home" else "home"]
                entry = {"g": g, "side": side, "opp": opp, "s": p["stats"], "team_id": p["team_id"]}
                self.logs[p["id"]].append(entry)
                self._index[(p["id"], g["gid"])] = entry
                if p["id"] not in self.people:
                    self.people[p["id"]] = {"id": p["id"], "name": p["name"], "short": p["short"],
                                            "team_id": p["team_id"]}
        for pid, log in self.logs.items():
            self.people[pid]["pos"] = self._position(pid, log)
        self.defense = self._defense()
        self.ctx = self._team_context()
        self._game_roles()

    def _position(self, pid: str, log: list[dict]) -> str:
        if self.sport == "basketball":
            return ""
        roster = sp.POS_MAP.get(self.roster_pos.get(pid, ""))
        if roster:
            return roster
        return Counter(_infer(e["s"]) for e in log[:10]).most_common(1)[0][0]

    # ------------------------------------------------------------ context and roles
    def _team_context(self) -> dict:
        """(gid, team id) -> {group: bucket} for every logged team game."""
        ctx = {}
        for tid, tg in self.team_games.items():
            for i, x in enumerate(tg):
                g = x["g"]
                prev = tg[i + 1]["g"]["date"] if i + 1 < len(tg) else None
                ctx[(g["gid"], tid)] = self._context(g["date"], x["side"] == "home", g.get("line"),
                                                     prev, x["team"].get("score"), x["opp"].get("score"))
        return ctx

    def _context(self, date, home, line, prev_date, pts=None, opp_pts=None) -> dict:
        c = {"Venue": "Home" if home else "Away",
             "Timeslot": sp.timeslot(self.sport, date),
             "Rest": sp.rest_bucket(self.sport, sp.days_between(date, prev_date) if prev_date else None),
             "Spread": sp.fav_bucket(sp.team_spread(line, home)),
             "Season": "This season" if not self.season_start or date >= self.season_start else "Last season"}
        if self.sport == "football":
            c["Day"] = sp.day_type(date)
        if pts is not None and opp_pts is not None:
            c["Result"] = "Win" if pts > opp_pts else "Loss"
        return c

    def _game_roles(self) -> None:
        """Role of each player in each game: depth rank at his position by usage
        that game (football), or Starter/Bench (basketball)."""
        if self.sport == "basketball":
            for g in self.games:
                for p in g["players"]:
                    if "starter" in p:
                        self._entry(p["id"], g["gid"])["role"] = "Starter" if p["starter"] else "Bench"
            return
        for g in self.games:
            groups: dict[tuple, list] = defaultdict(list)
            for p in g["players"]:
                pos = self.people[p["id"]]["pos"]
                if pos in sp.USAGE:
                    groups[(p["team_id"], pos)].append((sp.usage(p["stats"], pos), p["id"]))
            for (_tid, pos), rows in groups.items():
                rows.sort(key=lambda r: (-r[0], r[1]))
                for i, (_u, pid) in enumerate(rows, 1):
                    self._entry(pid, g["gid"])["role"] = f"{pos}{i}"

    def _entry(self, pid: str, gid: str) -> dict:
        return self._index.get((pid, gid), {})

    def role_now(self, pid: str) -> str | None:
        """Tonight's role: rank over the team's last ROLE_GAMES games."""
        person = self.people[pid]
        if self.sport == "basketball":
            last = [e.get("role") for e in self.logs[pid][:5] if e.get("role")]
            return Counter(last).most_common(1)[0][0] if last else None
        pos = person["pos"]
        if pos not in sp.USAGE:
            return None
        recent = self.team_games.get(person["team_id"], [])[:sp.ROLE_GAMES]
        totals: dict[str, float] = defaultdict(float)
        for x in recent:
            for p in x["g"]["players"]:
                if p["team_id"] == person["team_id"] and self.people[p["id"]]["pos"] == pos:
                    totals[p["id"]] += sp.usage(p["stats"], pos)
        order = sorted(totals, key=lambda k: (-totals[k], k))
        return f"{pos}{order.index(pid) + 1}" if pid in order else None

    def tonight(self, pid: str, game: dict, side: str, opp: dict, mk: str | None = None) -> dict:
        person = self.people[pid]
        tg = self.team_games.get(person["team_id"], [])
        c = self._context(game["date"], side == "home", game.get("line"), tg[0]["g"]["date"] if tg else None)
        c["Season"] = "This season"
        c["Role"] = self.role_now(pid)
        if mk:
            c["Opp defense"] = self.def_tier(opp.get("id"), person["pos"], mk)
        return c

    def def_tier(self, tid, pos, mk) -> str | None:
        d = self.defense.get((tid, pos or "ALL", mk))
        if not d:
            return None
        return "Soft D" if d["rank"] <= d["of"] / 3 else "Tough D" if d["rank"] > 2 * d["of"] / 3 else "Average D"

    def entry_ctx(self, e: dict, pos: str, mk: str) -> dict:
        """Context of one logged game for one player and market."""
        c = dict(self.ctx.get((e["g"]["gid"], e["team_id"]), {}))
        if e.get("role"):
            c["Role"] = e["role"]
        c["Opp defense"] = self.def_tier(e["opp"].get("id"), pos, mk)
        return c

    def _defense(self) -> dict:
        """(defense team id, position group, market) -> per-game amount allowed, this season."""
        per_game: dict[tuple, float] = defaultdict(float)
        for g in self.games:
            if self.season_start and g["date"] < self.season_start:
                continue
            for p in g["players"]:
                opp = g["away"] if p["team_id"] == g["home"].get("id") else g["home"]
                grp = self.people[p["id"]]["pos"] or "ALL"
                for mk, (_, fn, *_rest) in self.markets.items():
                    per_game[(opp.get("id"), grp, mk, g["gid"])] += fn(p["stats"])
        agg: dict[tuple, list[float]] = defaultdict(list)
        for (tid, grp, mk, _gid), v in per_game.items():
            agg[(tid, grp, mk)].append(v)
        avg = {k: sum(v) / len(v) for k, v in agg.items() if len(v) >= 2}
        ranks: dict[tuple, dict] = {}
        by_market: dict[tuple, list] = defaultdict(list)
        for (tid, grp, mk), v in avg.items():
            by_market[(grp, mk)].append((v, tid))
        for (grp, mk), rows in by_market.items():
            rows.sort(reverse=True)  # rank 1 allows the most
            for i, (v, tid) in enumerate(rows, 1):
                ranks[(tid, grp, mk)] = {"allowed": round(v, 1), "rank": i, "of": len(rows)}
        return ranks

    # ------------------------------------------------------------ player trends
    def roster(self, team_id: str) -> list[str]:
        """Players who appeared in any of the team's last 3 games."""
        recent = self.team_games.get(team_id, [])[:3]
        gids = {x["g"]["gid"] for x in recent}
        return [p["id"] for x in recent for p in x["g"]["players"]
                if p["team_id"] == team_id and x["g"]["gid"] in gids]

    def player_trends(self, odds_lines=None) -> list[dict]:
        out = []
        seen = set()
        for game in self.upcoming:
            for side in ("home", "away"):
                team, opp = game[side], game["away" if side == "home" else "home"]
                for pid in self.roster(team.get("id", "")):
                    if (pid, game["gid"]) in seen:
                        continue
                    seen.add((pid, game["gid"]))
                    book = (odds_lines or {}).get(norm(self.people[pid]["name"]), {})
                    out.extend(self._player_cards(pid, game, side, team, opp, book))
        out.sort(key=lambda c: (-c["score"], -c["recent"]["n"]))
        return out

    def _player_cards(self, pid, game, side, team, opp, book) -> list[dict]:
        log = self.logs[pid][:60]
        person = self.people[pid]
        tn = self.tonight(pid, game, side, opp)
        cards = []
        for mk, (label, fn, ladder, (stat, floor), positions) in self.markets.items():
            if positions and person["pos"] not in positions:
                continue
            recent = log[:10]
            if statistics.mean(e["s"].get(stat, 0) for e in recent) < floor:
                continue
            values = [fn(e["s"]) for e in log]
            offers = book.get(mk)
            if offers:  # real book lines: the strongest qualifying line per side
                best: dict[str, dict] = {}
                for (line, sd), prices in offers.items():
                    c = self._card(pid, mk, label, line, sd, values, log, game, side, team, opp, prices, tn)
                    if c and (sd not in best or c["score"] > best[sd]["score"]):
                        best[sd] = c
                cards.extend(best.values())
                continue
            for sd in ("over", "under"):
                if mk in ("anytime_td", "dd") and sd == "under":
                    continue
                rungs = ladder if sd == "under" else list(reversed(ladder))
                med = statistics.median(values[:10])
                for line in rungs:
                    if sd == "over" and line > max(values[:10]):
                        continue
                    if sd == "under" and (line < min(values[:10]) or line < 0.8 * med):
                        continue
                    c = self._card(pid, mk, label, line, sd, values, log, game, side, team, opp, None, tn)
                    if c:
                        cards.append(c)
                        break
        return cards

    def _card(self, pid, mk, label, line, sd, values, log, game, side, team, opp, prices, tn):
        h = hits(values, line, sd)
        k, n = best_window(h)
        if n < MIN_GAMES or k / n < MIN_RATE:
            return None
        h2h_idx = [i for i, e in enumerate(log) if e["opp"].get("id") == opp.get("id")][:10]
        hk, hn = rate([h[i] for i in h2h_idx])
        ven_idx = [i for i, e in enumerate(log) if e["side"] == side][:MAX_WINDOW]
        vk, vn = rate([h[i] for i in ven_idx])
        score = 0.6 * shrunk(k, n) + 0.2 * (shrunk(hk, hn) if hn else shrunk(k, n)) + 0.2 * shrunk(vk, vn)
        person = self.people[pid]
        d = self.defense.get((opp.get("id"), person["pos"] or "ALL", mk))
        best = None
        if prices:
            best = max(prices, key=lambda p: float(p["price"]))
        implied = american_to_prob(best["price"]) if best else None
        role_k, role_n = rate([h[i] for i, e in enumerate(log) if tn.get("Role") and e.get("role") == tn["Role"]][:MAX_WINDOW])
        slot_k, slot_n = rate([h[i] for i, e in enumerate(log)
                               if self.ctx.get((e["g"]["gid"], e["team_id"]), {}).get("Timeslot") == tn["Timeslot"]][:MAX_WINDOW])
        last20 = values[:MAX_WINDOW]
        return {
            "role": tn.get("Role"), "slot": tn["Timeslot"], "rest": tn["Rest"],
            "role_split": {"k": role_k, "n": role_n}, "slot_split": {"k": slot_k, "n": slot_n},
            "blast": ({"k": sum(v >= line * 1.5 for v in last20), "n": len(last20)}
                      if sd == "over" and line >= 1 else None),
            "kind": "player", "pid": pid, "name": person["name"], "short": person["short"],
            "pos": person["pos"], "team": team, "opp": opp, "home": side == "home",
            "gid": game["gid"], "date": game["date"], "market": mk, "label": label,
            "line": line, "side": sd, "price": best["price"] if best else None,
            "book": best["book"] if best else None, "prices": prices or [],
            "est": bool(best and best.get("est")),
            "recent": {"k": k, "n": n}, "h2h": {"k": hk, "n": hn}, "venue": {"k": vk, "n": vn},
            "defense": d, "score": round(score, 4),
            "edge": round(score - implied, 4) if implied else None,
        }

    # ------------------------------------------------------------ team trends
    def team_trends(self) -> list[dict]:
        out = []
        for game in self.upcoming:
            line = game.get("line") or {}
            for side in ("home", "away"):
                team, opp = game[side], game["away" if side == "home" else "home"]
                tg = [x for x in self.team_games.get(team.get("id", ""), []) if x["team"].get("score") is not None]
                if len(tg) < MIN_GAMES:
                    continue
                won = [x["team"]["score"] > x["opp"]["score"] for x in tg]
                rows = [("win", "Win", None, "over", won,
                         line.get("home_ml" if side == "home" else "away_ml"))]
                covers = []
                for x in tg:
                    sp = (x["g"].get("line") or {}).get("spread")
                    if sp is None:
                        covers.append(None)
                        continue
                    team_sp = sp if x["side"] == "home" else -sp
                    m = x["team"]["score"] - x["opp"]["score"] + team_sp
                    covers.append(None if m == 0 else m > 0)
                if line.get("spread") is not None:
                    tsp = line["spread"] if side == "home" else -line["spread"]
                    rows.append(("ats", f"{'+' if tsp > 0 else ''}{tsp:g} Spread", tsp, "over", covers, None))
                if line.get("total") is not None and side == "home":
                    totals = [x["team"]["score"] + x["opp"]["score"] for x in tg]
                    for sd in ("over", "under"):
                        rows.append(("total", f"{sd.title()} {line['total']:g} Game Pts", line["total"], sd,
                                     hits(totals, line["total"], sd), None))
                for mk, label, ln, sd, h, price in rows:
                    k, n = best_window(h)
                    if n < MIN_GAMES or k / n < MIN_RATE:
                        continue
                    h2h = [h[i] for i, x in enumerate(tg) if x["opp"].get("id") == opp.get("id")][:10]
                    ven = [h[i] for i, x in enumerate(tg) if x["side"] == side][:MAX_WINDOW]
                    hk, hn = rate(h2h)
                    vk, vn = rate(ven)
                    score = 0.6 * shrunk(k, n) + 0.2 * (shrunk(hk, hn) if hn else shrunk(k, n)) + 0.2 * shrunk(vk, vn)
                    implied = american_to_prob(price)
                    out.append({"kind": "team", "tid": team["id"], "name": team.get("name", ""),
                                "short": team.get("abbr", ""), "team": team, "opp": opp,
                                "home": side == "home", "gid": game["gid"], "date": game["date"],
                                "market": mk, "label": label, "line": ln, "side": sd, "price": price,
                                "book": line.get("book"), "prices": [],
                                "recent": {"k": k, "n": n}, "h2h": {"k": hk, "n": hn},
                                "venue": {"k": vk, "n": vn}, "defense": None, "score": round(score, 4),
                                "edge": round(score - implied, 4) if implied else None})
        out.sort(key=lambda c: -c["score"])
        return out

    # ------------------------------------------------------------ detail panel
    def player_detail(self, pid: str, mk: str, line: float, side: str, gid: str | None = None) -> dict:
        label, fn, ladder, *_ = self.markets[mk]
        log = self.logs.get(pid, [])[:60]
        values = [fn(e["s"]) for e in log]
        h = hits(values, line, side)
        cols = LOG_COLUMNS[self.sport]
        rows = []
        for e, v, hit in zip(log, values, h):
            g, t, o = e["g"], e["g"][e["side"]], e["opp"]
            res = ""
            if t.get("score") is not None and o.get("score") is not None:
                res = f"{'W' if t['score'] > o['score'] else 'L'} · {t['score']:g}-{o['score']:g}"
            rows.append({"date": g["date"][:10], "opp": o.get("abbr", ""), "home": e["side"] == "home",
                         "opp_id": o.get("id"), "result": res, "value": v, "hit": hit,
                         "stats": {k: e["s"].get(k, 0) for k, _ in cols}})
        season = [r for r in rows if not self.season_start or r["date"] >= self.season_start[:10]]

        def avg(rs):
            return {k: round(sum(r["stats"][k] for r in rs) / len(rs), 2) if rs else 0 for k, _ in cols}

        k, n = best_window(h)
        person = self.people.get(pid, {})
        tonight = {}
        game = next((g for g in self.upcoming if g["gid"] == gid), None) or next(
            (g for g in self.upcoming if person.get("team_id") in (g["home"].get("id"), g["away"].get("id"))), None)
        if game and person:
            side_t = "home" if game["home"].get("id") == person["team_id"] else "away"
            tonight = self.tonight(pid, game, side_t, game["away" if side_t == "home" else "home"], mk)
        ctx_rows = [{"hit": r["hit"], "value": r["value"], "ctx": self.entry_ctx(e, person.get("pos", ""), mk)}
                    for r, e in zip(rows, log)]
        for r, c in zip(rows, ctx_rows):
            r["role"], r["slot"] = c["ctx"].get("Role"), c["ctx"].get("Timeslot")
        step = ladder[1] - ladder[0] if len(ladder) > 1 else 1
        recent20 = values[:MAX_WINDOW]
        alt_line = line if side == "over" else sp.main_line(recent20) if recent20 else line
        return {"person": person, "market": mk, "label": label, "line": line,
                "side": side, "columns": cols, "rows": rows, "tonight": tonight,
                "splits": sp.splits(ctx_rows, tonight, self.sport),
                "alt": sp.alt_ups(recent20, alt_line, step) if recent20 else None,
                "averages": {"recent": {"gp": min(n, len(rows)), **avg(rows[:n])},
                             "season": {"gp": len(season), **avg(season)}},
                "median": statistics.median(values[:10]) if values else None}


    # ------------------------------------------------------------ alt ups board
    def alt_board(self, odds_lines=None) -> list[dict]:
        """Players who blow past their main line: how often (by 25% / 50%) and by how much."""
        out, seen = [], set()
        for game in self.upcoming:
            for side in ("home", "away"):
                team, opp = game[side], game["away" if side == "home" else "home"]
                for pid in self.roster(team.get("id", "")):
                    if (pid, game["gid"]) in seen:
                        continue
                    seen.add((pid, game["gid"]))
                    person, log = self.people[pid], self.logs[pid][:MAX_WINDOW]
                    if len(log) < 8:
                        continue
                    tn = self.tonight(pid, game, side, opp)
                    book = (odds_lines or {}).get(norm(person["name"]), {})
                    for mk, (label, fn, ladder, (stat, floor), positions) in self.markets.items():
                        if mk in ("dd", "pass_int") or (positions and person["pos"] not in positions):
                            continue
                        if statistics.mean(e["s"].get(stat, 0) for e in log[:10]) < floor:
                            continue
                        values = [fn(e["s"]) for e in log]
                        offers = book.get(mk) or {}
                        lines = Counter(ln for (ln, sd), prices in offers.items() if sd == "over"
                                        for _ in prices)
                        main = lines.most_common(1)[0][0] if lines else sp.main_line(values)
                        step = ladder[1] - ladder[0] if len(ladder) > 1 else 1
                        a = sp.alt_ups(values, main, step, 4)
                        p50 = a["plus50"]
                        # A main line below the market's lowest normal line (9.5 rec yds,
                        # 149.5 pass yds...) makes "+50%" noise from backups' tiny baselines.
                        if main < max(1, ladder[0]) or p50["k"] < 2:
                            continue
                        out.append({"kind": "alt", "pid": pid, "name": person["name"], "short": person["short"],
                                    "pos": person["pos"], "role": tn.get("Role"), "slot": tn["Timeslot"],
                                    "team": team, "opp": opp, "home": side == "home", "gid": game["gid"],
                                    "date": game["date"], "market": mk, "label": label, "line": main,
                                    "side": "over", "book_line": bool(lines), "alt": a,
                                    "score": round((p50["k"] + 1) / (p50["n"] + 4), 4)})
        out.sort(key=lambda c: (-c["score"], -c["alt"]["over"]["avg_margin"]))
        return out


def _infer(s: dict) -> str:
    if s.get("fga") or s.get("xpa"):
        return "K"
    if s.get("pass_att", 0) >= 3 and s.get("pass_att", 0) >= s.get("rush_att", 0):
        return "QB"
    if s.get("rush_att", 0) > s.get("rec", 0):
        return "RB"
    return "WR"


def norm(name: str) -> str:
    """Name key shared by ESPN and sportsbook feeds."""
    n = name.lower().replace(".", "").replace("'", "").replace("-", " ")
    parts = [p for p in n.split() if p not in ("jr", "sr", "ii", "iii", "iv", "v")]
    return " ".join(parts)
