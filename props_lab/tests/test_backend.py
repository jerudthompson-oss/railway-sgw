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
