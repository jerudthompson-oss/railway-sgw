"""Projections: a probability for every line, not a hit rate.

For each player and market tonight the model builds a full outcome
distribution, then reads off P(over) at the main line and every alt rung.

  mean  = opportunity x rate x opponent x game environment
    opportunity   recency-weighted volume: attempts, targets (football) or
                  minutes (basketball)
    rate          recency-weighted output per opportunity, pulled toward the
                  position's league rate when the sample is thin
    opponent      what tonight's defense allows to the position, vs league
    environment   fitted from history: spread (game script, blowouts),
                  game total (pace), back-to-back; also corrects any bias
  shape = negative binomial, var = mean + mean^2 / r, r fitted per market

Everything is fitted walk-forward: each historical projection sees only games
before it. The backtest fits the environment and shape on the older 60% of
games and grades the newer 40% against the hit-rate approach, at a stand-in
line (recent median, the same one Alt Ups uses). book_backtest grades the same
held-out games again at DraftKings' real closing line where ESPN still has it
(this season), with bets priced at -110. Tonight's edges use DraftKings lines at
an assumed -110, or real prices when ODDS_API_KEY is set.

Pro leagues first (PROJECT_LEAGUES, default nfl).
"""
from __future__ import annotations

import bisect
import json
import math
import os
import statistics
from collections import defaultdict
from pathlib import Path

import splits as sp
import trend_engine as te

PROJECT_LEAGUES = [x.strip() for x in os.environ.get("PROJECT_LEAGUES", "nfl").split(",") if x.strip()]
TRAIN_SHARE = 0.6
MIN_PRIOR = 5          # games of history before a projection is made

# Opportunity behind each market (None: projected per game directly).
OPP = {
    "football": {"pass_yds": ("pass_att",), "pass_att": None, "pass_td": ("pass_att",),
                 "pass_int": ("pass_att",), "rush_yds": ("rush_att",), "rush_att": None,
                 "rec_yds": ("tgt",), "rec": ("tgt",), "rush_rec_yds": ("rush_att", "tgt"),
                 "anytime_td": ("rush_att", "tgt"), "fg": None, "xp": None},
    "basketball": {mk: ("min",) for mk in te.MARKETS["basketball"]},
}
# Prior strength, in opportunities, pulling a thin sample toward the position rate.
PRIOR = {"pass_att": 120, "rush_att": 40, "tgt": 25, "rec": 20, "min": 150, None: 4}
HALF_LIFE = {"football": 6, "basketball": 10}       # games
DEF_WINDOW = {"football": 12, "basketball": 25}     # defense games used
LOOKBACK = 30
# Weight of a past game played in a different role (QB2 cameo for tonight's QB1,
# RB1 games for a back now RB2) relative to one in tonight's role. Tuned on the
# backtest: see book_backtest. 1.0 = roles ignored.
ROLE_W = float(os.environ.get("ROLE_W", "0.25"))
ROLE_POS = {"QB", "RB"}
# With a real book line, the final mean is line + w x (model - line): the book
# knows injuries, depth-chart moves and QB news the box scores do not. w per
# market was picked on the first half of the Sep-Dec 2026 DraftKings backtest and
# improved Brier on the second half in 7 of 9 markets (Pass Yards stays a loser
# even blended: the book's QB lines beat the model).
BOOK_W = {"rec": 0.75, "rec_yds": 0.5, "rush_yds": 0.25, "rush_att": 0.25, "rush_rec_yds": 0.25,
          "pass_yds": 0.25, "pass_att": 0.25, "pass_td": 0.75, "pass_int": 1.0}
# A book line outside the model's own 80% range almost always means news the
# model lacks (a backup now starting, a demoted back). The flag covers all of
# that player's props in the game, and flagged props are ranked last.    # starter/backup roles; receiver roles (WR2/WR3) shuffle week to week
BINARY = {"dd", "anytime_td", "pass_int"}
FEATURES = ("bias", "spread", "abs_spread", "total", "b2b")


# ---------------------------------------------------------------- distribution
class NB:
    """Negative binomial with mean mu and size r (r large -> Poisson)."""

    def __init__(self, mu: float, r: float):
        self.mu, self.r = max(mu, 1e-6), min(max(r, 0.05), 1e4)
        self._cdf: list[float] = []

    def cdf(self, k: int) -> float:
        if k < 0:
            return 0.0
        if k >= len(self._cdf):
            mu, r = self.mu, self.r
            lq, lmu = math.log(r / (r + mu)), math.log(mu / (r + mu))
            n = len(self._cdf)
            lp = r * lq if n == 0 else self._lp
            acc = self._cdf[-1] if n else 0.0
            for i in range(n, k + 1):
                if i > 0:
                    lp += math.log((i - 1 + r) / i) + lmu
                acc += math.exp(lp)
                self._cdf.append(min(acc, 1.0))
            self._lp = lp
        return self._cdf[k]

    def p_over(self, line: float) -> float:
        return 1 - self.cdf(math.floor(line)) if line != int(line) else 1 - self.cdf(int(line))

    def p_under(self, line: float) -> float:
        return self.cdf(math.ceil(line) - 1)

    def quantile(self, q: float) -> int:
        k = 0
        while self.cdf(k) < q and k < 5000:
            k += 1
        return k


class Bern:
    def __init__(self, p: float):
        self.p = min(max(p, 0.001), 0.999)
        self.mu = self.p

    def p_over(self, line):
        return self.p if line < 1 else 0.0

    def p_under(self, line):
        return 1 - self.p if line < 1 else 1.0

    def quantile(self, q):
        return 1 if q > 1 - self.p else 0


# ---------------------------------------------------------------- running sums
class Cum:
    """Values tagged by date; sums over the last `last` values strictly before a date."""

    def __init__(self):
        self.rows: list[tuple] = []

    def add(self, date: str, *vals):
        self.rows.append((date, vals))

    def done(self):
        self.rows.sort(key=lambda r: r[0])
        self.dates = [r[0] for r in self.rows]
        self.pre = [[0.0] * len(self.rows[0][1])] if self.rows else [[]]
        for _, vals in self.rows:
            self.pre.append([a + b for a, b in zip(self.pre[-1], vals)])
        return self

    def before(self, date: str, last: int | None = None) -> tuple[list[float], int]:
        if not self.rows:
            return [], 0
        j = bisect.bisect_left(self.dates, date)
        i = max(0, j - last) if last else 0
        return [b - a for a, b in zip(self.pre[i], self.pre[j])], j - i


def solve(a: list[list[float]], b: list[float]) -> list[float]:
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        m[c], m[p] = m[p], m[c]
        if abs(m[c][c]) < 1e-12:
            continue
        for r in range(n):
            if r != c:
                f = m[r][c] / m[c][c]
                m[r] = [x - f * y for x, y in zip(m[r], m[c])]
    return [m[i][n] / m[i][i] if abs(m[i][i]) > 1e-12 else 0.0 for i in range(n)]


# ---------------------------------------------------------------- model
class Projector:
    def __init__(self, lg: te.League):
        self.lg, self.sport = lg, lg.sport
        self.hl = HALF_LIFE[self.sport]
        self._tgt_ok = any(e["s"].get("tgt") for log in lg.logs.values() for e in log[:5])
        self._build_cums()
        self.avg_total = statistics.mean([g["line"]["total"] for g in lg.games
                                          if (g.get("line") or {}).get("total") is not None] or [0])
        self.records = self._history()
        self.coef, self.size = self._fit(self.records)
        self.cal = _platt(self._calib_pairs(self.records, self.coef, self.size))
        self.report = self._backtest()

    # -------------------------------------------------- helpers
    def _grp(self, pid):
        return self.lg.people[pid].get("pos") or "ALL"

    def _opp_keys(self, mk):
        keys = OPP[self.sport].get(mk)
        if keys and not self._tgt_ok:
            keys = tuple("rec" if k == "tgt" else k for k in keys)
        return keys

    def _opp(self, s, keys):
        return sum(s.get(k, 0) for k in keys)

    def _eligible(self, pid, mk, prior) -> bool:
        _, _, _, (stat, floor), positions = self.lg.markets[mk]
        if positions and self.lg.people[pid]["pos"] not in positions:
            return False
        return statistics.mean(e["s"].get(stat, 0) for e in prior[:10]) >= floor

    def _build_cums(self):
        """Position rates and defense allowed, queryable as of any date."""
        lg = self.lg
        self.rate_cum: dict[tuple, Cum] = defaultdict(Cum)      # (grp, mk) -> (out, opp)
        allowed: dict[tuple, float] = defaultdict(float)
        dates = {}
        for g in lg.games:
            for p in g["players"]:
                grp = self._grp(p["id"])
                opp_id = (g["away"] if p["team_id"] == g["home"].get("id") else g["home"]).get("id")
                for mk, (_, fn, *_r) in lg.markets.items():
                    v = fn(p["stats"])
                    keys = self._opp_keys(mk)
                    o = self._opp(p["stats"], keys) if keys else 1.0
                    if o > 0:
                        self.rate_cum[(grp, mk)].add(g["date"], v, o)
                    allowed[(opp_id, grp, mk, g["gid"])] += v
                    dates[g["gid"]] = g["date"]
        self.def_cum: dict[tuple, Cum] = defaultdict(Cum)       # (team, grp, mk) -> allowed
        self.lgdef_cum: dict[tuple, Cum] = defaultdict(Cum)     # (grp, mk) -> allowed
        for (tid, grp, mk, gid), v in allowed.items():
            self.def_cum[(tid, grp, mk)].add(dates[gid], v)
            self.lgdef_cum[(grp, mk)].add(dates[gid], v)
        for d in (self.rate_cum, self.def_cum, self.lgdef_cum):
            for c in d.values():
                c.done()

    # -------------------------------------------------- one projection
    def base(self, pid: str, mk: str, prior: list[dict], date: str, opp_id, role: str | None = None) -> float:
        """Mean before the environment fit. prior: games before `date`, newest first.
        role: the player's expected role; games in another role count ROLE_W as much."""
        fn = self.lg.markets[mk][1]
        grp = self._grp(pid)
        keys = self._opp_keys(mk)
        rows = prior[:LOOKBACK]
        w = [0.5 ** (i / self.hl) for i in range(len(rows))]
        if role and ROLE_W < 1 and grp in ROLE_POS and any(e.get("role") == role for e in rows):
            w = [wi * (1 if e.get("role") == role else ROLE_W) for wi, e in zip(w, rows)]
        (out, opp_sum), _ = self.rate_cum[(grp, mk)].before(date) if (grp, mk) in self.rate_cum else ([0, 0], 0)
        g_rate = out / opp_sum if opp_sum else 0.0
        k = PRIOR[keys[0] if keys else None]
        if keys:
            opps = [self._opp(e["s"], keys) for e in rows]
            vol = sum(wi * o for wi, o in zip(w, opps)) / sum(w)
            num = sum(wi * fn(e["s"]) for wi, e in zip(w, rows))
            den = sum(wi * o for wi, o in zip(w, opps))
            mu = vol * (num + k * g_rate) / (den + k)
        else:
            num = sum(wi * fn(e["s"]) for wi, e in zip(w, rows))
            mu = (num + k * g_rate) / (sum(w) + k)
        return mu * self._defense(opp_id, grp, mk, date)

    def _defense(self, opp_id, grp, mk, date) -> float:
        c = self.def_cum.get((opp_id, grp, mk))
        lgc = self.lgdef_cum.get((grp, mk))
        if not c or not lgc:
            return 1.0
        (s,), n = c.before(date, DEF_WINDOW[self.sport]) or ([0], 0)
        if n == 0:
            return 1.0
        (ls,), ln = lgc.before(date)
        if not ln or not ls:
            return 1.0
        ratio = (s / n) / (ls / ln)
        return min(1.3, max(0.7, 1 + (ratio - 1) * n / (n + 6)))

    def features(self, line: dict | None, home: bool, rest: str) -> list[float]:
        s = sp.team_spread(line, home)
        t = (line or {}).get("total")
        return [1.0, (s or 0) / 10, abs(s or 0) / 10,
                ((t - self.avg_total) / 10) if t is not None else 0.0,
                1.0 if rest == "Back-to-back" else 0.0]

    def dist(self, mk: str, mu: float, x: list[float], coef=None, size=None):
        coef, size = coef or self.coef, size or self.size
        b = coef.get(mk)
        m = min(1.5, max(0.6, sum(bi * xi for bi, xi in zip(b, x)))) if b else 1.0
        if mk == "dd":
            return Bern(mu * m)
        return NB(mu * m, size.get(mk, 5.0))

    # -------------------------------------------------- history and fit
    def _history(self) -> list[dict]:
        """Walk-forward base projections for every logged player-game."""
        lg, out = self.lg, []
        for pid, log in lg.logs.items():
            for i, e in enumerate(log):
                prior = log[i + 1:i + 1 + LOOKBACK]
                if len(prior) < MIN_PRIOR:
                    break
                g = e["g"]
                ctx = lg.ctx.get((g["gid"], e["team_id"]), {})
                x = self.features(g.get("line"), e["side"] == "home", ctx.get("Rest", ""))
                for mk, (_, fn, *_r) in lg.markets.items():
                    if not self._eligible(pid, mk, prior):
                        continue
                    mu = self.base(pid, mk, prior, g["date"], e["opp"].get("id"), prior[0].get("role"))
                    if mu <= 0:
                        continue
                    vals = [fn(p["s"]) for p in prior[:10]]
                    out.append({"pid": pid, "gid": g["gid"], "mk": mk, "date": g["date"], "mu": mu, "x": x,
                                "y": max(0.0, fn(e["s"])), "prior10": vals})
        out.sort(key=lambda r: r["date"])
        return out

    @staticmethod
    def _fit(recs: list[dict]) -> tuple[dict, dict]:
        """Per market: environment multiplier (ridge WLS on actual/mean) and NB size."""
        by: dict[str, list] = defaultdict(list)
        for r in recs:
            by[r["mk"]].append(r)
        coef, size = {}, {}
        nf = len(FEATURES)
        for mk, rs in by.items():
            if len(rs) < 40:
                continue
            a = [[0.0] * nf for _ in range(nf)]
            b = [0.0] * nf
            for r in rs:
                w, y = r["mu"], r["y"] / r["mu"]
                for i in range(nf):
                    b[i] += w * r["x"][i] * y
                    for j in range(nf):
                        a[i][j] += w * r["x"][i] * r["x"][j]
            lam = 0.05 * a[0][0]
            for i in range(1, nf):
                a[i][i] += lam
            a[0][0] += lam * 0.01
            b[0] += lam * 0.01          # intercept leans toward 1
            coef[mk] = solve(a, b)
            if mk == "dd":
                continue
            num = den = 0.0
            for r in rs:
                m = min(1.5, max(0.6, sum(bi * xi for bi, xi in zip(coef[mk], r["x"]))))
                mu = r["mu"] * m
                num += (r["y"] - mu) ** 2 - mu
                den += mu * mu
            inv_r = num / den if den else 0.0
            size[mk] = 1 / inv_r if inv_r > 1e-4 else 1e4
        return coef, size

    def _backtest(self) -> dict:
        recs = self.records
        if len(recs) < 100:
            return {"n": 0, "markets": [], "note": "not enough history yet"}
        cut = recs[int(len(recs) * TRAIN_SHARE)]["date"]
        train = [r for r in recs if r["date"] < cut]
        test = [r for r in recs if r["date"] >= cut]
        coef, size = self._fit(train)
        cal = _platt(self._calib_pairs(train, coef, size))
        self._bt = (cut, coef, size, cal)       # reused by book_backtest
        rows: dict[str, list] = defaultdict(list)
        for r in test:
            line = sp.main_line(r["prior10"])
            if r["y"] == line:
                continue
            d = self.dist(r["mk"], r["mu"], r["x"], coef, size)
            pm = min(max(calibrate(d.p_over(line), cal), 0.01), 0.99)
            k = sum(v > line for v in r["prior10"])
            pt = te.shrunk(k, len(r["prior10"]))
            hit = r["y"] > line
            mean_m = d.mu
            rows[r["mk"]].append((pm, pt, hit, abs(r["y"] - mean_m), abs(r["y"] - statistics.mean(r["prior10"]))))
        return {"train_until": cut[:10], "n": len(test), "markets": [_grade(self.lg, mk, v) for mk, v in rows.items()],
                "overall": _grade(self.lg, "all", [x for v in rows.values() for x in v])}

    def book_backtest(self, closing: dict) -> dict | None:
        """Grade the held-out games against the real closing line.

        closing: {gid: {pid: {market: {"line", "open"}}}} (espn_lines). Uses the
        same fit as _backtest (games before its cut only). Bets are priced at
        -110 because ESPN publishes lines without prices."""
        if not getattr(self, "_bt", None) or not closing:
            return None
        cut, coef, size, cal = self._bt
        win = 100 / 110
        rows: dict[str, list] = defaultdict(list)
        dates = []
        for r in self.records:
            if r["date"] < cut:
                continue
            bl = closing.get(r["gid"], {}).get(r["pid"], {}).get(r["mk"])
            if not bl or r["y"] == bl["line"]:
                continue
            line = bl["line"]
            d = self.blend(r["mk"], self.dist(r["mk"], r["mu"], r["x"], coef, size), r["mu"], r["x"], line, coef, size)
            pm = min(max(calibrate(d.p_over(line), cal), 0.01), 0.99)
            pt = te.shrunk(sum(v > line for v in r["prior10"]), len(r["prior10"]))
            rows[r["mk"]].append((pm, pt, r["y"] > line))
            dates.append(r["date"][:10])

        def grade(mk, rs):
            n = len(rs)
            out = {"market": mk, "label": self.lg.markets[mk][0] if mk in self.lg.markets else "All markets",
                   "n": n, "over_rate": round(sum(h for *_, h in rs) / n, 3),
                   "model_hit": round(sum((pm >= .5) == h for pm, _, h in rs) / n, 3),
                   "trend_hit": round(sum((pt >= .5) == h for _, pt, h in rs if pt != .5) /
                                      max(1, sum(pt != .5 for _, pt, _ in rs)), 3),
                   "brier": round(sum((pm - h) ** 2 for pm, _, h in rs) / n, 4),
                   "brier_trend": round(sum((pt - h) ** 2 for _, pt, h in rs) / n, 4)}
            out["skill"] = round(1 - out["brier"] / out["brier_trend"], 3) if out["brier_trend"] else None
            for t in (55, 60):
                bets = [(pm >= .5) == h for pm, _, h in rs if abs(pm - .5) >= t / 100 - .5]
                k = sum(bets)
                out[f"bets{t}"] = {"n": len(bets), "hit": round(k / len(bets), 3) if bets else None,
                                   "units": round(k * win - (len(bets) - k), 2),
                                   "roi": round((k * win - (len(bets) - k)) / len(bets), 3) if bets else None}
            return out

        if not rows:
            return {"n": 0, "markets": []}
        return {"n": sum(len(v) for v in rows.values()), "from": min(dates), "to": max(dates),
                "price": -110, "book": "DraftKings (via ESPN)",
                "markets": [grade(mk, v) for mk, v in rows.items()],
                "overall": grade("all", [x for v in rows.values() for x in v])}

    def blend(self, mk, d, mu0, x, line, coef=None, size=None):
        """Pull the distribution's mean toward a real book line (BOOK_W)."""
        w = BOOK_W.get(mk, 1.0)
        if w >= 1 or d.mu <= 0 or mk in BINARY:
            return d
        target = max(0.01, line + w * (d.mu - line))
        return self.dist(mk, mu0 * target / d.mu, x, coef, size)

    def _calib_pairs(self, recs, coef, size) -> list[tuple[float, bool]]:
        out = []
        for r in recs[-40000:]:
            line = sp.main_line(r["prior10"])
            if r["y"] != line:
                out.append((self.dist(r["mk"], r["mu"], r["x"], coef, size).p_over(line), r["y"] > line))
        return out

    def p(self, d, line: float, side: str) -> float:
        """Calibrated probability of one side of a line."""
        raw = d.p_over(line) if side == "over" else d.p_under(line)
        return calibrate(raw, self.cal)

    # -------------------------------------------------- tonight
    def board(self, odds_lines=None) -> list[dict]:
        lg, out, seen = self.lg, [], set()
        for game in lg.upcoming:
            for side in ("home", "away"):
                team, opp = game[side], game["away" if side == "home" else "home"]
                for pid in lg.roster(team.get("id", "")):
                    if (pid, game["gid"]) in seen:
                        continue
                    seen.add((pid, game["gid"]))
                    prior = lg.logs[pid][:LOOKBACK]
                    if len(prior) < MIN_PRIOR:
                        continue
                    tn = lg.tonight(pid, game, side, opp)
                    x = self.features(game.get("line"), side == "home", tn.get("Rest", ""))
                    book = (odds_lines or {}).get(te.norm(lg.people[pid]["name"]), {})
                    for mk in lg.markets:
                        if not self._eligible(pid, mk, prior):
                            continue
                        row = self.project(pid, mk, prior, game, side, team, opp, x, book.get(mk) or {}, tn)
                        if row:
                            out.append(row)
        news = {(r["pid"], r["gid"]): r["flag"] for r in out if r["flag"]}
        for r in out:
            if not r["flag"] and (r["pid"], r["gid"]) in news:
                r["flag"] = news[(r["pid"], r["gid"])]
        # With prices: biggest edge first. Without: where the model most disagrees with the
        # player's recent median; yes/no markets (fixed 0.5 line) go after those.
        out.sort(key=lambda r: (bool(r["flag"]), -(r["edge"] if r["edge"] is not None else -1),
                                r["market"] in BINARY and not r["book_line"], -r["conf"]))
        return out

    def project(self, pid, mk, prior, game, side, team, opp, x, offers, tn) -> dict | None:
        lg = self.lg
        label, fn, ladder, *_ = lg.markets[mk]
        mu0 = self.base(pid, mk, prior, game["date"], opp.get("id"), prior[0].get("role") or tn.get("Role"))
        if mu0 <= 0:
            return None
        d = self.dist(mk, mu0, x)
        raw = d.mu
        vals = [fn(e["s"]) for e in prior[:10]]
        overs = {ln for (ln, s) in offers if s == "over"}
        main = max(overs, key=lambda ln: len(offers[(ln, "over")])) if overs else sp.main_line(vals)
        flag = None
        if overs:
            if mk not in BINARY and not d.quantile(0.1) <= main <= d.quantile(0.9):
                flag = ("Book line far above the model: role change or news?" if main > raw
                        else "Book line far below the model: injury or demotion?")
            d = self.blend(mk, d, mu0, x, main)
        step = ladder[1] - ladder[0] if len(ladder) > 1 else 1
        rungs = [round(main + i * step, 1) for i in range(5)] if mk != "dd" else [main]
        po, pu = self.p(d, main, "over"), self.p(d, main, "under")
        best = None
        for (ln, s), prices in offers.items():
            p = self.p(d, ln, s)
            top = max(prices, key=lambda q: float(q["price"]))
            imp = te.american_to_prob(top["price"])
            if imp and (best is None or p - imp > best["edge"]):
                best = {"line": ln, "side": s, "p": round(p, 3), "price": top["price"], "book": top["book"],
                        "est": bool(top.get("est")),
                        "edge": round(p - imp, 3)}
        if not overs and main < max(1, ladder[0]) and mk != "dd":
            return None
        person = lg.people[pid]
        return {"kind": "proj", "pid": pid, "name": person["name"], "short": person["short"],
                "pos": person["pos"], "role": tn.get("Role"), "slot": tn.get("Timeslot"),
                "team": team, "opp": opp, "home": side == "home", "gid": game["gid"], "date": game["date"],
                "market": mk, "label": label, "line": main, "book_line": bool(overs),
                "mean": round(d.mu, 1), "model_mean": round(raw, 1), "flag": flag, "p10": d.quantile(0.1), "median": d.quantile(0.5),
                "p90": d.quantile(0.9), "p_over": round(po, 3), "p_under": round(pu, 3),
                "fair_over": sp.american(po), "fair_under": sp.american(pu),
                "side": "over" if po >= pu else "under", "conf": round(abs(po - pu), 3),
                "last10": round(statistics.mean(vals), 1) if vals else None,
                "rungs": [{"line": ln, "p": round(self.p(d, ln, "over"), 3),
                           "fair": sp.american(self.p(d, ln, "over"))} for ln in rungs],
                "best": best, "edge": best["edge"] if best else None}


def _logit(p):
    p = min(max(p, 1e-4), 1 - 1e-4)
    return math.log(p / (1 - p))


def calibrate(p: float, ab: tuple[float, float]) -> float:
    if p <= 0 or p >= 1:
        return p
    a, b = ab
    return 1 / (1 + math.exp(-(a * _logit(p) + b)))


def _platt(pairs: list[tuple[float, bool]]) -> tuple[float, float]:
    """Logistic recalibration p' = s(a*logit(p) + b), fitted by Newton's method.
    Pulls in a model that is too sure of itself at the extremes."""
    if len(pairs) < 200:
        return 1.0, 0.0
    a, b = 1.0, 0.0
    xs = [(_logit(p), 1.0 if h else 0.0) for p, h in pairs]
    for _ in range(25):
        ga = gb = haa = hab = hbb = 0.0
        for x, y in xs:
            q = 1 / (1 + math.exp(-(a * x + b)))
            e, w = q - y, q * (1 - q)
            ga += e * x; gb += e
            haa += w * x * x; hab += w * x; hbb += w
        det = haa * hbb - hab * hab
        if abs(det) < 1e-12:
            break
        da, db = (hbb * ga - hab * gb) / det, (haa * gb - hab * ga) / det
        a, b = a - da, b - db
        if abs(da) + abs(db) < 1e-6:
            break
    return round(a, 4), round(b, 4)


def _grade(lg, mk, rows) -> dict:
    n = len(rows)
    if not n:
        return {"market": mk, "n": 0}
    brier_m = sum((pm - h) ** 2 for pm, _, h, *_ in rows) / n
    brier_t = sum((pt - h) ** 2 for _, pt, h, *_ in rows) / n
    ll_m = -sum(math.log(pm if h else 1 - pm) for pm, _, h, *_ in rows) / n
    ll_t = -sum(math.log(min(max(pt, .01), .99) if h else 1 - min(max(pt, .01), .99)) for _, pt, h, *_ in rows) / n
    bins = []
    for lo in range(0, 100, 10):
        b = [(pm, h) for pm, _, h, *_ in rows if lo <= pm * 100 < lo + 10]
        if b:
            bins.append({"lo": lo / 100, "hi": (lo + 10) / 100, "n": len(b),
                         "pred": round(sum(p for p, _ in b) / len(b), 3),
                         "hit": round(sum(h for _, h in b) / len(b), 3)})
    # Confident calls: the model at 60%+ either way, how often it was right.
    conf = [(pm >= .5) == h for pm, _, h, *_ in rows if abs(pm - .5) >= .1]
    conf_t = [(pt >= .5) == h for _, pt, h, *_ in rows if abs(pt - .5) >= .1]
    return {"market": mk, "label": lg.markets[mk][0] if mk in lg.markets else "All markets", "n": n,
            "brier": round(brier_m, 4), "brier_trend": round(brier_t, 4),
            "skill": round(1 - brier_m / brier_t, 3) if brier_t else None,
            "logloss": round(ll_m, 4), "logloss_trend": round(ll_t, 4),
            "mae": round(sum(r[3] for r in rows) / n, 2), "mae_last10": round(sum(r[4] for r in rows) / n, 2),
            "conf_n": len(conf), "conf_hit": round(sum(conf) / len(conf), 3) if conf else None,
            "conf_trend_n": len(conf_t), "conf_trend_hit": round(sum(conf_t) / len(conf_t), 3) if conf_t else None,
            "calibration": bins}


# ---------------------------------------------------------------- live track record
class Ledger:
    """Tonight's projections saved before kickoff, graded when the box score lands."""

    def __init__(self, league: str, data_dir: str):
        self.path = Path(data_dir) / f"ledger_{league}.json"
        try:
            self.rows = json.loads(self.path.read_text())
        except Exception:
            self.rows = {}

    def record(self, board: list[dict], now_iso: str) -> None:
        for r in board:
            if r["date"] <= now_iso:
                continue      # started: keep the last pre-game projection
            key = f'{r["gid"]}|{r["pid"]}|{r["market"]}'
            prev = self.rows.get(key, {})
            if prev.get("actual") is None:
                self.rows[key] = {"gid": r["gid"], "pid": r["pid"], "market": r["market"], "date": r["date"],
                                  "name": r["name"], "line": r["line"], "mean": r["mean"],
                                  "p_over": r["p_over"], "best": r["best"]}

    def grade(self, lg: te.League) -> None:
        for row in self.rows.values():
            if row.get("actual") is not None:
                continue
            e = lg._index.get((row["pid"], row["gid"]))
            if e and row["market"] in lg.markets:
                row["actual"] = lg.markets[row["market"]][1](e["s"])

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.rows))
        except OSError as exc:
            print(f"ledger save: {exc}", flush=True)

    def summary(self) -> dict:
        graded = [r for r in self.rows.values() if r.get("actual") is not None and r["actual"] != r["line"]]
        n = len(graded)
        out = {"pending": sum(1 for r in self.rows.values() if r.get("actual") is None), "graded": n}
        if n:
            out["brier"] = round(sum((r["p_over"] - (r["actual"] > r["line"])) ** 2 for r in graded) / n, 4)
            conf = [(r["p_over"] >= .5) == (r["actual"] > r["line"]) for r in graded if abs(r["p_over"] - .5) >= .1]
            out["conf_n"], out["conf_hit"] = len(conf), round(sum(conf) / len(conf), 3) if conf else None
            bets = [r for r in graded if r.get("best") and r["best"]["edge"] > 0]
            units = 0.0
            for r in bets:
                b = r["best"]
                won = r["actual"] > b["line"] if b["side"] == "over" else r["actual"] < b["line"]
                if r["actual"] == b["line"]:
                    continue
                price = float(b["price"])
                units += (price / 100 if price > 0 else 100 / -price) if won else -1
            out["value_bets"], out["units"] = len(bets), round(units, 2)
        out["recent"] = sorted(graded, key=lambda r: r["date"], reverse=True)[:50]
        return out


def detail(proj: Projector, pid: str, mk: str, gid: str | None) -> dict | None:
    """Tonight's projection for one player and market (detail drawer)."""
    lg = proj.lg
    person = lg.people.get(pid)
    if not person or mk not in lg.markets:
        return None
    game = next((g for g in lg.upcoming if g["gid"] == gid), None) or next(
        (g for g in lg.upcoming if person["team_id"] in (g["home"].get("id"), g["away"].get("id"))), None)
    prior = lg.logs.get(pid, [])[:LOOKBACK]
    if not game or len(prior) < MIN_PRIOR:
        return None
    side = "home" if game["home"].get("id") == person["team_id"] else "away"
    team, opp = game[side], game["away" if side == "home" else "home"]
    tn = lg.tonight(pid, game, side, opp)
    x = proj.features(game.get("line"), side == "home", tn.get("Rest", ""))
    return proj.project(pid, mk, prior, game, side, team, opp, x, {}, tn)
