"""Run from props_lab/:  python -m unittest discover tests"""
import json
import random
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "backend"))

import espn_client as espn  # noqa: E402
import trend_engine as trends  # noqa: E402


def fixture(name):
    return json.loads((HERE / "fixtures" / f"{name}.json").read_text())


class ParseTests(unittest.TestCase):
    def test_nba_box(self):
        g = espn.parse_summary("nba", "401910007", fixture("espn_nba_game_summary"))
        self.assertEqual(g["home"]["abbr"], "CLE")
        self.assertEqual(g["away"]["abbr"], "MEM")
        self.assertEqual(g["line"]["spread"], -4.5)
        self.assertEqual(g["line"]["total"], 239.5)
        coward = next(p for p in g["players"] if p["name"] == "Cedric Coward")
        self.assertEqual(coward["stats"]["pts"], 20)
        self.assertEqual(coward["stats"]["tpm"], 4)
        self.assertEqual(coward["stats"]["min"], 33)
        # DNP players are not a game played.
        self.assertFalse(any(p["name"] == "Karim Lopez" for p in g["players"]))

    def test_cfb_box(self):
        g = espn.parse_summary("ncaaf", "401856760", fixture("espn_ncaaf_game_summary"))
        self.assertEqual((g["home"]["abbr"], g["home"]["score"]), ("UGA", 63))
        haynes = next(p for p in g["players"] if p["name"] == "Justice Haynes")
        self.assertEqual(haynes["stats"]["rush_yds"], 88)
        self.assertEqual(haynes["stats"]["rush_att"], 14)
        self.assertEqual(haynes["short"], "J. Haynes")
        self.assertFalse(any(p["name"].lower() == "team" for p in g["players"]))
        kicker = [p for p in g["players"] if p["stats"].get("xpa")]
        self.assertTrue(kicker and kicker[0]["stats"]["xp"] == 8)


class MathTests(unittest.TestCase):
    def test_hits_and_push(self):
        self.assertEqual(trends.hits([10, 5, 7], 7, "over"), [True, False, None])
        self.assertEqual(trends.rate([True, False, None]), (1, 2))

    def test_best_window_prefers_sample(self):
        h = [True] * 9 + [False] + [False] * 10
        self.assertEqual(trends.best_window(h), (9, 10))
        self.assertEqual(trends.best_window([True, True]), (0, 0))  # under MIN_GAMES

    def test_odds(self):
        self.assertAlmostEqual(trends.american_to_prob(-150), 0.6)
        self.assertAlmostEqual(trends.american_to_prob(150), 0.4)


def synthetic_league():
    """Two NBA-like teams with 20 past games each, one upcoming meeting."""
    rnd = random.Random(7)
    teams = {t: {"id": t, "abbr": t, "name": t, "logo": ""} for t in ("AAA", "BBB", "CCC")}
    games = []
    for i in range(20):
        for team, opp in (("AAA", "CCC"), ("BBB", "CCC") if i % 2 else ("BBB", "AAA")):
            home = i % 2 == 0
            ts, os_ = 100 + rnd.randint(0, 20), 100 + rnd.randint(0, 20)
            h, a = (team, opp) if home else (opp, team)
            hs, as_ = (ts, os_) if home else (os_, ts)
            players = [
                {"id": f"{team}1", "name": f"Star {team}", "short": f"S. {team}", "pos": "", "team_id": team,
                 "stats": {"min": 34, "pts": 28 + rnd.randint(-3, 6), "reb": 5, "ast": 7, "tpm": 3, "tpa": 8,
                           "stl": 1, "blk": 0}},
                {"id": f"{opp}1", "name": f"Star {opp}", "short": f"S. {opp}", "pos": "", "team_id": opp,
                 "stats": {"min": 30, "pts": 12 + rnd.randint(-4, 4), "reb": 9, "ast": 2, "tpm": 0, "tpa": 1,
                           "stl": 0, "blk": 1}},
            ]
            games.append({"gid": f"{i}{team}", "league": "nba", "date": f"2026-{10 + i // 10:02d}-{1 + i % 10 * 2:02d}T00:00Z",
                          "home": {**teams[h], "score": hs}, "away": {**teams[a], "score": as_},
                          "line": {"spread": -3.5, "total": 210.5}, "players": players})
    upcoming = [{"gid": "next", "date": "2026-12-09T00:00Z", "home": teams["AAA"], "away": teams["BBB"],
                 "line": {"spread": -2.5, "total": 215.5, "home_ml": -140, "away_ml": 120}}]
    return trends.League("nba", "basketball", games, upcoming, "2026-10-01")


class EngineTests(unittest.TestCase):
    def test_player_trends(self):
        lg = synthetic_league()
        cards = lg.player_trends()
        self.assertTrue(cards)
        star = [c for c in cards if c["pid"] == "AAA1" and c["market"] == "pts" and c["side"] == "over"]
        self.assertEqual(len(star), 1)  # one rung per market and side
        c = star[0]
        self.assertGreaterEqual(c["recent"]["k"] / c["recent"]["n"], trends.MIN_RATE)
        self.assertGreater(c["line"], 20)  # the most demanding rung, not Over 4.5
        for c in cards:
            self.assertGreaterEqual(c["recent"]["n"], trends.MIN_GAMES)

    def test_detail_and_defense(self):
        lg = synthetic_league()
        d = lg.player_detail("AAA1", "pts", 24.5, "over")
        self.assertEqual(len(d["rows"]), 30)  # 20 own games + 10 as an opponent
        self.assertTrue(all(r["hit"] == (r["value"] > 24.5) for r in d["rows"]))
        self.assertIn(("CCC", "ALL", "pts"), lg.defense)

    def test_team_trends(self):
        cards = synthetic_league().team_trends()
        for c in cards:
            self.assertIn(c["market"], ("win", "ats", "total"))


if __name__ == "__main__":
    unittest.main()


import splits as sp  # noqa: E402


class SplitsTests(unittest.TestCase):
    def test_timeslots_eastern(self):
        self.assertEqual(sp.timeslot("football", "2026-11-28T17:00Z"), "Noon")        # 12:00 ET
        self.assertEqual(sp.timeslot("football", "2026-11-29T00:30Z"), "Prime")       # 7:30 PM ET
        self.assertEqual(sp.timeslot("football", "2026-11-29T03:30Z"), "After dark")  # 10:30 PM ET
        self.assertEqual(sp.timeslot("basketball", "2026-11-19T00:00Z"), "Evening")   # 7:00 PM ET
        self.assertEqual(sp.day_type("2026-11-28T17:00Z"), "Saturday")

    def test_rest(self):
        self.assertEqual(sp.rest_bucket("basketball", 1), "Back-to-back")
        self.assertEqual(sp.rest_bucket("football", 4), "Short week")
        self.assertEqual(sp.rest_bucket("football", 14), "Extra rest")
        self.assertEqual(sp.days_between("2026-11-20T00:30Z", "2026-11-19T00:30Z"), 1)

    def test_alt_ups(self):
        a = sp.alt_ups([30, 10, 20, 15, 25], 14.5, 5, rungs=2)
        self.assertEqual([(r["line"], r["k"]) for r in a["ladder"]], [(14.5, 4), (19.5, 3), (24.5, 2)])
        self.assertEqual(a["over"]["k"], 4)
        self.assertEqual(a["over"]["avg_margin"], round((15.5 + 5.5 + 0.5 + 10.5) / 4, 1))
        self.assertEqual(a["plus50"]["k"], 2)   # 30 and 25 are >= 21.75
        self.assertEqual(sp.american(0.5), -100)
        self.assertEqual(sp.american(0.25), 300)
        self.assertEqual(sp.main_line([17, 17, 17]), 16.5)

    def test_splits_flags_tonight(self):
        rows = [{"hit": True, "value": 20, "ctx": {"Venue": "Home"}},
                {"hit": False, "value": 5, "ctx": {"Venue": "Away"}},
                {"hit": True, "value": 18, "ctx": {"Venue": "Home"}}]
        venue = sp.splits(rows, {"Venue": "Home"}, "basketball")[0]
        self.assertEqual(venue["group"], "Venue")
        self.assertEqual(venue["buckets"][0], {"label": "Home", "k": 2, "n": 2, "avg": 19.0, "tonight": True})

    def test_roster_parse(self):
        cfb = espn.parse_roster(fixture("espn_ncaaf_team_roster"))
        nba = espn.parse_roster(fixture("espn_nba_team_roster"))
        self.assertIn("TE", cfb.values())
        self.assertTrue(nba and all(nba.values()))


class RoleTests(unittest.TestCase):
    def test_football_roles_use_roster(self):
        g = espn.parse_summary("ncaaf", "401856760", fixture("espn_ncaaf_game_summary"))
        roster = espn.parse_roster(fixture("espn_ncaaf_team_roster"))
        lg = trends.League("ncaaf", "football", [g], [], "", roster)
        uga = [p for p in g["players"] if p["team_id"] == g["home"]["id"]]
        rbs = sorted((p for p in uga if lg.people[p["id"]]["pos"] == "RB"),
                     key=lambda p: -p["stats"].get("rush_att", 0))
        self.assertEqual(lg._entry(rbs[0]["id"], g["gid"])["role"], "RB1")
        self.assertEqual(lg.role_now(rbs[0]["id"]), "RB1")
        tes = [p for p in uga if roster.get(p["id"]) == "TE"]
        for p in tes:
            self.assertTrue(lg._entry(p["id"], g["gid"]).get("role", "TE").startswith("TE"))

    def test_nba_starter_roles(self):
        g = espn.parse_summary("nba", "401910007", fixture("espn_nba_game_summary"))
        lg = trends.League("nba", "basketball", [g], [])
        coward = next(p for p in g["players"] if p["name"] == "Cedric Coward")
        self.assertEqual(lg.role_now(coward["id"]), "Starter")


import math  # noqa: E402
from datetime import datetime, timedelta  # noqa: E402

import projections as pj  # noqa: E402


def sim_nba(n_teams=10, days=70, seed=3):
    """A league whose true rates are known: minutes x per-minute rate x defense x pace."""
    rnd = random.Random(seed)
    teams = {f"T{i}": {"id": f"T{i}", "abbr": f"T{i}", "name": f"T{i}", "logo": ""} for i in range(n_teams)}
    dfac = {t: rnd.uniform(0.85, 1.15) for t in teams}
    roster = {t: [(f"{t}p{j}", rnd.uniform(22, 36), rnd.uniform(0.3, 0.9)) for j in range(6)] for t in teams}

    def pois(lam):
        lam = rnd.gammavariate(8, lam / 8)
        return max(0, round(rnd.gauss(lam, math.sqrt(lam)))) if lam > 0 else 0

    games, start = [], datetime(2025, 10, 20)
    for d in range(days):
        ids = list(teams)
        rnd.shuffle(ids)
        for a in range(0, n_teams, 2):
            h, aw = ids[a], ids[a + 1]
            total = round(rnd.gauss(225, 7) * 2) / 2
            players = []
            for t, o in ((h, aw), (aw, h)):
                for pid, mins, ppm in roster[t]:
                    m = round(mins * rnd.uniform(.85, 1.15))
                    players.append({"id": pid, "name": pid, "short": pid, "pos": "", "team_id": t, "starter": True,
                                    "stats": {"min": m, "pts": pois(ppm * m * dfac[o] * total / 225), "reb": pois(.2 * m),
                                              "ast": pois(.12 * m), "tpm": pois(.06 * m), "tpa": round(.15 * m),
                                              "stl": pois(.03 * m), "blk": pois(.02 * m)}})
            games.append({"gid": f"g{d}{h}", "league": "nba", "date": (start + timedelta(days=d)).strftime("%Y-%m-%dT%H:%MZ"),
                          "home": {**teams[h], "score": 110}, "away": {**teams[aw], "score": 104},
                          "line": {"spread": -3.0, "total": total}, "players": players})
    up = [{"gid": "next", "date": (start + timedelta(days=days + 1)).strftime("%Y-%m-%dT%H:%MZ"),
           "home": teams["T0"], "away": teams["T1"], "line": {"spread": -4.5, "total": 231.5}}]
    return trends.League("nba", "basketball", games, up, "2025-10-01")


class ProjectionTests(unittest.TestCase):
    def test_negative_binomial(self):
        d = pj.NB(20, 6)
        self.assertAlmostEqual(d.cdf(400), 1.0, places=6)
        mean = sum(k * (d.cdf(k) - d.cdf(k - 1)) for k in range(400))
        self.assertAlmostEqual(mean, 20, delta=0.05)
        self.assertAlmostEqual(d.p_over(19.5) + d.p_under(19.5), 1.0, places=9)
        self.assertLess(d.p_over(30.5), d.p_over(19.5))
        self.assertAlmostEqual(d.p_over(20) + d.p_under(20) + (d.cdf(20) - d.cdf(19)), 1.0, places=9)  # push

    def test_platt_identity_and_shrink(self):
        self.assertAlmostEqual(pj.calibrate(0.7, (1.0, 0.0)), 0.7)
        rnd = random.Random(1)
        pairs = []
        for _ in range(4000):   # a model twice as confident as it should be
            true = rnd.uniform(.3, .7)
            pairs.append((1 / (1 + math.exp(-2 * math.log(true / (1 - true)))), rnd.random() < true))
        a, _b = pj._platt(pairs)
        self.assertAlmostEqual(a, 0.5, delta=0.12)

    def test_cum_before_is_strict(self):
        c = pj.Cum()
        for d, v in (("2026-01-01", 1), ("2026-01-02", 2), ("2026-01-03", 4)):
            c.add(d, v)
        c.done()
        self.assertEqual(c.before("2026-01-03"), ([3], 2))
        self.assertEqual(c.before("2026-01-04", last=1), ([4], 1))

    def test_model_beats_hit_rates_and_is_calibrated(self):
        p = pj.Projector(sim_nba())
        o = p.report["overall"]
        self.assertGreater(o["n"], 2000)
        self.assertGreater(o["skill"], 0.0)            # better Brier than the hit-rate method
        self.assertLessEqual(o["mae"], o["mae_last10"])
        for b in o["calibration"]:
            if b["n"] >= 300:
                self.assertLess(abs(b["pred"] - b["hit"]), 0.08, b)
        # walk-forward: no projection uses its own game
        r = p.records[0]
        self.assertTrue(all(isinstance(v, (int, float)) for v in r["prior10"]))

    def test_board_and_ledger(self):
        lg = sim_nba(days=30)
        p = pj.Projector(lg)
        board = p.board()
        self.assertTrue(board)
        row = board[0]
        self.assertLessEqual(row["p10"], row["median"])
        self.assertLessEqual(row["median"], row["p90"])
        self.assertAlmostEqual(row["p_over"] + row["p_under"], 1.0, delta=0.08)
        ps = [r["p"] for r in row["rungs"]]
        self.assertEqual(ps, sorted(ps, reverse=True))   # higher alt lines are less likely
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            led = pj.Ledger("nba", tmp)
            led.record(board, "2025-01-01T00:00Z")
            led.save()
            self.assertEqual(pj.Ledger("nba", tmp).summary()["pending"], len(board))

    def test_odds_edge(self):
        lg = sim_nba(days=30)
        p = pj.Projector(lg)
        pid = "T0p0"
        book = {trends.norm(pid): {"pts": {(10.5, "over"): [{"book": "x", "price": -110}],
                                           (10.5, "under"): [{"book": "x", "price": -110}]}}}
        rows = [r for r in p.board(book) if r["pid"] == pid and r["market"] == "pts"]
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["book_line"])
        self.assertEqual(rows[0]["line"], 10.5)
        b = rows[0]["best"]
        self.assertAlmostEqual(b["edge"], b["p"] - trends.american_to_prob(-110), places=3)


class EspnLinesTests(unittest.TestCase):
    """DraftKings lines from ESPN's propBets feed (no prices: -110 assumed)."""
    ITEMS = [
        {"athlete": {"$ref": "http://x/seasons/2026/athletes/15847?lang=en"},
         "type": {"id": "13", "name": "Total Receiving Yards (incl. overtime)"},
         "current": {"target": {"value": 45.5}}, "open": {"target": {"value": 42.5}}},
        {"athlete": {"$ref": "http://x/seasons/2026/athletes/15847?lang=en"},
         "type": {"id": "31", "name": "Anytime Touchdown Scorer"}, "current": {}, "open": {}},
        {"athlete": {"$ref": "http://x/seasons/2026/athletes/15847?lang=en"},
         "type": {"id": "195", "name": "Receiving Yards Milestones"},
         "current": {"target": {"value": 15.0}}},
        {"team": {"$ref": "http://x/teams/12"}, "type": {"name": "Team Total Points"},
         "current": {"target": {"value": 24.5}}},
    ]

    def test_parse_keeps_main_lines_only(self):
        import espn_lines
        got = espn_lines.parse(self.ITEMS)
        self.assertEqual(got, {"15847": {"rec_yds": {"line": 45.5, "open": 42.5}}})

    def test_book_and_merge(self):
        import espn_lines
        people = {"15847": {"name": "Travis Kelce"}}
        book = espn_lines.book({"g1": espn_lines.parse(self.ITEMS)}, people, trends.norm)
        offers = book[trends.norm("Travis Kelce")]["rec_yds"]
        self.assertEqual(set(offers), {(45.5, "over"), (45.5, "under")})
        self.assertEqual(offers[(45.5, "over")][0]["price"], -110)
        self.assertTrue(offers[(45.5, "over")][0]["est"])
        real = {trends.norm("Travis Kelce"): {"rec_yds": {(45.5, "over"): [{"book": "DraftKings", "price": -125}]}}}
        merged = espn_lines.merge(book, real)["travis kelce"]["rec_yds"]
        self.assertEqual(merged[(45.5, "over")], [{"book": "DraftKings", "price": -125}])
        self.assertTrue(merged[(45.5, "under")][0]["est"])


class BookBlendTests(unittest.TestCase):
    """With a real line, the mean moves to line + w x (model - line)."""
    class _P:
        def dist(self, mk, mu, x, coef=None, size=None):
            return pj.NB(mu, 5)

    def test_blend_weights(self):
        p = self._P()
        out = pj.Projector.blend(p, "pass_yds", pj.NB(100, 5), 100, [], 200)   # w = 0.25
        self.assertAlmostEqual(out.mu, 175, places=6)
        out = pj.Projector.blend(p, "rec", pj.NB(6, 5), 6, [], 4)              # w = 0.75
        self.assertAlmostEqual(out.mu, 5.5, places=6)
        same = pj.NB(0.4, 5)
        self.assertIs(pj.Projector.blend(p, "pass_int", same, 0.4, [], 0.5), same)


class PickCheckTests(unittest.TestCase):
    def test_signals_and_grade(self):
        import pick_check as pc
        vals = [6, 5, 7, 4, 6, 5, 8, 6, 3, 5]           # newest first; line 3.5
        s = pc.signals(vals, vals, [], vals, 3.5, 1.0, 24)
        self.assertEqual(s["l10"], (9, 10))
        self.assertEqual(s["net"], 4)                   # L10, L5, line 36% under median, venue
        self.assertEqual(pc.grade("rec", s["net"]), ("over", "Play"))
        self.assertEqual(pc.grade("rec", s["net"], 1.5), ("over", "Lean"))    # juiced tiny line
        self.assertEqual(pc.grade("rec", s["net"], 3.5), ("over", "Play"))
        self.assertEqual(pc.grade("rush_yds", s["net"]), ("over", "Fade"))
        self.assertEqual(pc.grade("rush_yds", -2), ("under", "Lean"))
        self.assertEqual(pc.grade("rec", 1), ("over", "Lean"))
        self.assertEqual(pc.grade("pass_int", 1), ("over", "Pass"))
        u = pc.signals([1, 2, 0, 1, 2, 1, 0, 3, 1, 2], [], [1, 0], [], 3.5, 0.85, 17.5)
        self.assertEqual(len(u["under"]), 5)            # L10 0/10, line far above median, D, H2H, total


class PickLedgerTests(unittest.TestCase):
    def test_record_freeze_grade(self):
        import tempfile
        import pick_check as pc

        def row(pid, grade, side, line, date="2026-12-13T18:00Z"):
            return {"gid": "g1", "pid": pid, "market": "rec", "label": "Receptions", "name": pid,
                    "team": {"abbr": "KC"}, "opp": {"abbr": "CIN"}, "home": False, "date": date,
                    "line": line, "side": side, "grade": grade, "net": 3 if side == "over" else -3,
                    "over": ["a"], "under": ["b"]}

        class LG:
            games = [{"gid": "g1"}]
            markets = {"rec": ("Receptions", lambda s: s.get("rec", 0))}
            _index = {("p1", "g1"): {"s": {"rec": 5}}, ("p2", "g1"): {"s": {"rec": 5}}}

        with tempfile.TemporaryDirectory() as d:
            led = pc.Ledger("nfl", d)
            led.record([row("p1", "Play", "over", 3.5), row("p2", "Lean", "under", 4.5),
                        row("p3", "Play", "under", 2.5), row("p4", "Pass", None, 1.5)], "2026-12-12T00:00Z")
            self.assertEqual(set(led.rows), {"g1|p1|rec", "g1|p2|rec", "g1|p3|rec"})
            led.record([row("p1", "Lean", "over", 4.5)], "2026-12-13T19:00Z")    # after kickoff: frozen
            self.assertEqual(led.rows["g1|p1|rec"]["line"], 3.5)
            self.assertEqual(led.pending_gids("2026-12-14T00:00Z"), {"g1"})
            led.grade(LG())
            self.assertEqual([led.rows[f"g1|{p}|rec"]["result"] for p in ("p1", "p2", "p3")], ["win", "loss", "void"])
            led.save()
            sm = pc.Ledger("nfl", d).summary()
            self.assertEqual((sm["record"]["Play"]["wins"], sm["record"]["Play"]["voids"]), (1, 1))
            self.assertEqual(sm["record"]["Lean"]["losses"], 1)
