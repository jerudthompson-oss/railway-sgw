"""Pick Check: grade each real book line on the player's own trends.

No averaging across players: for one player, one market and tonight's
DraftKings line, count the trend signals that point over and under:

  OVER points                          UNDER points
  cleared this line 8+ of last 10      cleared it under 4 of last 10
  cleared it 4+ of last 5              line 25%+ above his L10 median
  line 25%+ below his L10 median       30% or less at this venue (5+ games)
  70%+ at this venue (5+ games)        tough defense for his position
                                       under in every meeting with this opponent (2+)
                                       his team's implied total under 19

net = over points - under points; |net| >= 2 is a pick.

Signals were chosen on the first half of the 2026 NFL season (Sep 10 - Oct 24)
against DraftKings closing lines and held on the second half (Oct 25 - Dec 8):
net 2+ overs 58.2% (509), net 2+ unders 54.2% (1,349), at -110 break-even 52.4%.
The market table comes from the same split: only market/sides that won in BOTH
halves are "Play"; ones that lost in both are "Fade". backtest() re-runs all of
this on every refresh so the numbers move as the season goes on.
"""
from __future__ import annotations

import json
import statistics
from collections import defaultdict

import splits as sp

PICK_NET = 2
# Won in both halves of the 2026 split -> Play. Lost in both -> Fade (do not bet,
# whatever the trends say). Everything else -> Lean at most.
PLAY = {("rec", "over"), ("rec", "under"), ("rec_yds", "over"), ("pass_td", "under")}
FADE = {("rush_yds", "over"), ("rush_att", "over"), ("rush_rec_yds", "over"),
        ("pass_yds", "over"), ("pass_yds", "under"), ("pass_att", "over"), ("pass_att", "under")}
WIN = 100 / 110
# Overs on tiny reception lines (0.5, 1.5) hit often but DraftKings prices them
# around -200 and worse, so the -110 record overstates them: Lean at most.
JUICED = {"rec": 1.5}
# QBs and RBs: only games in their current role count (a QB2's cameos say nothing
# about a start). Fewer than ROLE_MIN such games -> Pass.
ROLE_POS = {"QB", "RB"}
ROLE_MIN = 5


def signals(vals, season_vals, h2h_vals, venue_vals, line, defense, implied) -> dict:
    """Trend signals for one line. vals etc.: the player's results, newest first."""
    def rate(xs):
        return (sum(x > line for x in xs), len(xs))

    l5, l10, ssn, h2h, ven = rate(vals[:5]), rate(vals[:10]), rate(season_vals), rate(h2h_vals[:3]), rate(venue_vals[:10])
    med = statistics.median(vals[:10]) if vals else 0
    gap = (line - med) / max(med, 1)
    over, under = [], []
    if l10[1] >= 8 and l10[0] >= 0.8 * l10[1]:
        over.append(f"Cleared {line} in {l10[0]} of last {l10[1]}")
    if l5[1] >= 5 and l5[0] >= 4:
        over.append(f"{l5[0]} of last 5 over")
    if gap <= -0.25:
        over.append(f"Line {abs(gap):.0%} below his L10 median ({med:g})")
    if ven[1] >= 5 and ven[0] >= 0.7 * ven[1]:
        over.append(f"{ven[0]}/{ven[1]} over at this venue")
    if l10[1] >= 5 and l10[0] < 0.4 * l10[1]:
        under.append(f"Cleared {line} in only {l10[0]} of last {l10[1]}")
    if gap >= 0.25:
        under.append(f"Line {gap:.0%} above his L10 median ({med:g})")
    if ven[1] >= 5 and ven[0] <= 0.3 * ven[1]:
        under.append(f"{ven[0]}/{ven[1]} over at this venue")
    if defense < 0.9:
        under.append(f"Tough defense ({defense:.2f}x what the position averages)")
    if h2h[1] >= 2 and h2h[0] == 0:
        under.append(f"Under in all {h2h[1]} recent games vs this opponent")
    if implied is not None and implied < 19:
        under.append(f"Team implied total {implied:.1f}")
    return {"over": over, "under": under, "net": len(over) - len(under),
            "l5": l5, "l10": l10, "season": ssn, "h2h": h2h, "venue": ven,
            "median": med, "avg": round(statistics.mean(vals[:10]), 1) if vals else None, "gap": round(gap, 3)}


def grade(mk: str, net: int, line: float | None = None) -> tuple[str | None, str]:
    """(side, grade) for a market, net points and the book line."""
    if net == 0:
        return None, "Pass"
    side = "over" if net > 0 else "under"
    if (mk, side) in FADE:
        return side, "Fade"
    if abs(net) >= PICK_NET:
        juiced = side == "over" and line is not None and line <= JUICED.get(mk, -1)
        return side, "Play" if (mk, side) in PLAY and not juiced else "Lean"
    return side, "Lean" if (mk, side) in PLAY else "Pass"


def role_games(lg, pid, prior):
    """(games that count, role note). For QBs/RBs only games in the last game's role."""
    if lg.people[pid].get("pos") not in ROLE_POS or not prior or not prior[0].get("role"):
        return prior, None
    role = prior[0]["role"]
    same = [p for p in prior if p.get("role") == role]
    return same, (None if len(same) >= ROLE_MIN else f"Only {len(same)} games as {role}")


def _inputs(lg, pid, prior, mk, opp_id, home, game_line, season_start):
    fn = lg.markets[mk][1]
    vals = [fn(p["s"]) for p in prior]
    season = [fn(p["s"]) for p in prior if p["g"]["date"] >= season_start]
    h2h = [fn(p["s"]) for p in prior if p["opp"].get("id") == opp_id]
    ven = [fn(p["s"]) for p in prior if (p["side"] == "home") == home]
    spread = sp.team_spread(game_line, home)
    total = (game_line or {}).get("total")
    implied = None if spread is None or total is None else total / 2 - spread / 2
    return vals, season, h2h, ven, implied


def _defense(projector, lg, pid, opp_id, mk, date):
    if projector is None:
        return 1.0
    return projector._defense(opp_id, projector._grp(pid), mk, date)


def board(lg, projector, lines_now: dict, season_start: str, proj_rows: list[dict]) -> list[dict]:
    """Tonight: every DraftKings line, graded. lines_now: {gid: {pid: {mk: {"line", "open"}}}}."""
    model = {(r["pid"], r["gid"], r["market"]): r for r in proj_rows}
    out = []
    for game in lg.upcoming:
        by_pid = lines_now.get(game["gid"], {})
        for pid, mks in by_pid.items():
            if pid not in lg.people or len(lg.logs.get(pid, [])) < 4:
                continue
            person = lg.people[pid]
            home = game["home"].get("id") == person["team_id"]
            team, opp = (game["home"], game["away"]) if home else (game["away"], game["home"])
            prior, thin = role_games(lg, pid, lg.logs[pid])
            for mk, v in mks.items():
                if mk not in lg.markets:
                    continue
                vals, season, h2h, ven, implied = _inputs(lg, pid, prior, mk, opp.get("id"), home,
                                                          game.get("line"), season_start)
                s = signals(vals, season, h2h, ven, v["line"],
                            _defense(projector, lg, pid, opp.get("id"), mk, game["date"]), implied)
                side, g = grade(mk, s["net"], v["line"])
                if thin and g != "Fade":
                    side, g = None, "Pass"
                m = model.get((pid, game["gid"], mk))
                out.append({"kind": "check", "pid": pid, "name": person["name"], "short": person["short"],
                            "pos": person["pos"], "team": team, "opp": opp, "home": home, "gid": game["gid"],
                            "date": game["date"], "market": mk, "label": lg.markets[mk][0],
                            "line": v["line"], "open": v["open"], "side": side, "grade": g, **s, "thin": thin,
                            "last10": vals[:10], "implied": implied,
                            "model": None if not m else {"mean": m["mean"], "p_over": m["p_over"]}})
    order = {"Play": 0, "Lean": 1, "Pass": 2, "Fade": 3}
    out.sort(key=lambda r: (order[r["grade"]], -abs(r["net"]), r["date"]))
    return out


def backtest(lg, projector, closing: dict, season_start: str) -> dict | None:
    """Every finished game with a DraftKings closing line, graded exactly as tonight's
    board would have graded it (only games before it), split into halves by date."""
    rows = []
    for pid, log in lg.logs.items():
        for i, e in enumerate(log):
            bl = closing.get(e["g"]["gid"], {}).get(pid)
            prior, thin = role_games(lg, pid, log[i + 1:])
            if not bl or len(prior) < 4 or thin:
                continue
            for mk, v in bl.items():
                if mk not in lg.markets:
                    continue
                y = lg.markets[mk][1](e["s"])
                if y == v["line"]:
                    continue
                vals, season, h2h, ven, implied = _inputs(lg, pid, prior, mk, e["opp"].get("id"),
                                                          e["side"] == "home", e["g"].get("line"), season_start)
                s = signals(vals, season, h2h, ven, v["line"],
                            _defense(projector, lg, pid, e["opp"].get("id"), mk, e["g"]["date"]), implied)
                side, g = grade(mk, s["net"], v["line"])
                if side:
                    rows.append((e["g"]["date"][:10], mk, side, g, (y > v["line"]) == (side == "over"), abs(s["net"])))
    if not rows:
        return None
    dates = sorted(r[0] for r in rows)
    cut = dates[len(dates) // 2]

    def summ(rs):
        n, k = len(rs), sum(r[4] for r in rs)
        return {"n": n, "hit": round(k / n, 3) if n else None, "units": round(k * WIN - (n - k), 1)}

    def halves(rs):
        return {"all": summ(rs), "first": summ([r for r in rs if r[0] < cut]),
                "second": summ([r for r in rs if r[0] >= cut])}

    by = defaultdict(list)
    for r in rows:
        by[(r[1], r[2])].append(r)
    return {"from": dates[0], "to": dates[-1], "cut": cut,
            "grades": {g: halves([r for r in rows if r[3] == g]) for g in ("Play", "Lean", "Fade")},
            "markets": [{"market": mk, "label": lg.markets[mk][0], "side": side, **halves(
                [r for r in rs if r[5] >= PICK_NET])} for (mk, side), rs in sorted(by.items())]}


# ---------------------------------------------------------------- live record
class Ledger:
    """Tonight's Play and Lean picks saved before kickoff and graded from the box score.

    The last pre-kickoff grade counts (lines and grades move during the week).
    A player with no box-score line after his game is void: football box scores
    only list players who recorded a stat, so a DNP and a zero look the same."""

    def __init__(self, league: str, data_dir: str):
        from pathlib import Path
        self.path = Path(data_dir) / f"pickcheck_{league}.json"
        try:
            self.rows = json.loads(self.path.read_text())
        except Exception:
            self.rows = {}

    def record(self, board: list[dict], now_iso: str) -> None:
        for r in board:
            key = f'{r["gid"]}|{r["pid"]}|{r["market"]}'
            if r["date"] <= now_iso or self.rows.get(key, {}).get("result"):
                continue                       # started or graded: frozen
            if r["grade"] not in ("Play", "Lean") and key not in self.rows:
                continue
            self.rows[key] = {"gid": r["gid"], "pid": r["pid"], "market": r["market"], "label": r["label"],
                              "name": r["name"], "team": r["team"].get("abbr"), "opp": r["opp"].get("abbr"),
                              "home": r["home"], "date": r["date"], "line": r["line"], "side": r["side"],
                              "grade": r["grade"], "net": r["net"],
                              "why": r["over"] if r["side"] == "over" else r["under"] if r["side"] == "under" else [],
                              "saved": now_iso}

    def pending_gids(self, before_iso: str) -> set[str]:
        """Ungraded picks whose game started before `before_iso` (final by now)."""
        return {r["gid"] for r in self.rows.values()
                if not r.get("result") and r["grade"] in ("Play", "Lean") and r["date"] < before_iso}

    def grade(self, lg, extra_games: list[dict] = ()) -> None:
        """Grade from the league's logged games plus any finished games fetched for it."""
        stats = {(pid, gid): e["s"] for (pid, gid), e in lg._index.items()}
        done = {g["gid"] for g in lg.games}
        for g in extra_games:
            done.add(g["gid"])
            for p in g["players"]:
                stats[(p["id"], g["gid"])] = p["stats"]
        for row in self.rows.values():
            if row.get("result") or row["gid"] not in done or row["grade"] not in ("Play", "Lean"):
                continue
            s = stats.get((row["pid"], row["gid"]))
            if s is None or row["market"] not in lg.markets:
                row["result"], row["actual"] = "void", None
                continue
            y = lg.markets[row["market"]][1](s)
            row["actual"] = y
            row["result"] = "push" if y == row["line"] else "win" if (y > row["line"]) == (row["side"] == "over") else "loss"

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.rows))
        except OSError as exc:
            print(f"pick ledger save: {exc}", flush=True)

    def summary(self) -> dict:
        live = [r for r in self.rows.values() if r["grade"] in ("Play", "Lean")]
        out = {}
        for g in ("Play", "Lean"):
            rs = [r for r in live if r["grade"] == g]
            w = sum(r.get("result") == "win" for r in rs)
            lo = sum(r.get("result") == "loss" for r in rs)
            out[g] = {"wins": w, "losses": lo, "pushes": sum(r.get("result") == "push" for r in rs),
                      "voids": sum(r.get("result") == "void" for r in rs),
                      "pending": sum(not r.get("result") for r in rs),
                      "hit": round(w / (w + lo), 3) if w + lo else None, "units": round(w * WIN - lo, 2)}
        graded = sorted((r for r in live if r.get("result")), key=lambda r: r["date"], reverse=True)
        return {"record": out, "recent": graded[:60]}
