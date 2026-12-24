"""Score Edgehalla's posted 2026 live Questionable-RB unders by practice status, spread and role.

    python questionable_rb_live.py DATA_DIR

Calls and consensus prices: edgehalla_live_2026.csv, copied from
https://www.edgehalla.com/nfl/insights/prop-lab/betting-test on 2026-12-24.
Practice status, spreads, snaps and yards: nflverse. Results are re-graded from the box score.
"""
import os, sys
import numpy as np
import pandas as pd
from scipy.stats import binomtest
D = sys.argv[1] if len(sys.argv) > 1 else "."
norm = lambda s: s.str.lower().str.replace(r"[^a-z ]", "", regex=True).str.replace(r" (jr|sr|ii|iii)$", "", regex=True)
c = pd.read_csv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "edgehalla_live_2026.csv"))
c = c.replace({"away": {"LAR": "LA"}, "home": {"LAR": "LA"}})
gm = pd.read_parquet(f"{D}/games.parquet").query("season == 2026")
gm["d"] = pd.to_datetime(gm.gameday)
c["d"] = pd.to_datetime(c.date); c["i"] = range(len(c))
m = c.merge(gm[["game_id", "week", "d", "away_team", "home_team", "spread_line"]],
            left_on=["away", "home"], right_on=["away_team", "home_team"], how="left", suffixes=("", "_g"))
assert m.game_id.notna().all() and len(m) == len(c), "a call did not match one game"
assert ((m.d - m.d_g).dt.days.abs() <= 1).all()
m["key"] = norm(m.player)
inj = pd.read_parquet(f"{D}/injuries_2026.parquet"); inj["key"] = norm(inj.full_name)
m = m.merge(inj[["week", "key", "report_status", "practice_status"]], on=["week", "key"], how="left")
sn = pd.read_parquet(f"{D}/snap_counts_2026.parquet"); sn["key"] = norm(sn.player)
m = m.merge(sn[["game_id", "key", "offense_pct"]], on=["game_id", "key"], how="left")
st = pd.read_parquet(f"{D}/stats_player_week_2026.parquet"); st["key"] = norm(st.player_display_name)
m = m.merge(st[["game_id", "key", "carries", "rushing_yards"]], on=["game_id", "key"], how="left")
assert len(m) == len(c)
m["prac"] = m.practice_status.str.extract(r"^(Did Not|Limited|Full)")[0].fillna("not listed")
act = np.where(m.market == "rush yds", m.rushing_yards, m.carries)
bad = m[(m.result != "Void") & pd.notna(act) & ((act < m.line) != (m.result == "Won"))]
print("graded calls that disagree with the box score:", len(bad))
if len(bad): print(bad[["date", "player", "market", "line", "carries", "rushing_yards", "result"]])
print("Voids:", (m.result == "Void").sum(), " no box score:", int(m[m.result != "Void"].rushing_yards.isna().sum()))
m = m[m.result != "Void"]
y = m[m.market == "rush yds"]
print(y[["date", "player", "line", "price", "report_status", "prac", "spread_line", "offense_pct", "rushing_yards", "result"]].to_string(index=False))
def r(n, x):
    w, k = int((x.result == "Won").sum()), len(x)
    if not k: return print(f"{n:42s} none")
    lo, hi = binomtest(w, k).proportion_ci(method="wilson")
    print(f"{n:42s} {w}-{k-w}  {100*w/k:.0f}% [{100*lo:.0f}-{100*hi:.0f}]  {x.units.sum():+.2f}u  ROI {100*x.units.mean():+.0f}%")
print(); r("all calls", m); r("rush attempts", m[m.market != "rush yds"]); r("rush yards", y)
pr = y.prac.isin(["Limited", "Did Not"]) & (y.report_status == "Questionable"); big = y.spread_line.abs() >= 7; lead = y.line >= 35
for p in y.prac.unique(): r(f"  yards, last practice {p}", y[y.prac == p])
r("yards, Q + Lim/DNP", y[pr]); r("yards, Q + Lim/DNP, line 35+ (lead back)", y[pr & lead])
r("yards, any practice, spread 7+", y[big]); r("yards, Q + Lim/DNP, spread 7+", y[pr & big])
r("full rule: Lim/DNP, 7+, line 35+", y[pr & big & lead])
q = binomtest(int((y.result == "Won").sum()), len(y), .605, alternative="less")
print(f"chance of a yards record this bad if the true rate were 60.5%: {q.pvalue:.3f}")
