"""Do Questionable lead backs who missed or were limited in their last practice lose work?

    python questionable_rb.py DATA_DIR

There are no prop prices here. It measures workload and yards against (a) the back's
own prior games that season and (b) a stand-in line: the median yards a model
predicts for a back with that form, spread and total, fitted on un-listed backs from the OTHER
seasons. The stand-in line knows nothing about the injury, so its under rate is
what you would win if the book ignored the listing, NOT what you would win at real lines.

Everything is point-in-time. Lead back = most carries per game over the team's
backs' last 6 games that season (min 3 games, min 8 carries a game).
"""
import sys
import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from scipy.stats import binomtest

D = sys.argv[1] if len(sys.argv) > 1 else "."
YEARS = range(2020, 2027)


def load(name):
    return pd.concat([pd.read_parquet(f"{D}/{name}_{y}.parquet").assign(season=y) for y in YEARS],
                     ignore_index=True)


ids = pd.read_parquet(f"{D}/players.parquet")[["pfr_id", "gsis_id"]].dropna().drop_duplicates("pfr_id")
snaps = load("snap_counts")
snaps = snaps[snaps.position.isin(["RB", "HB"]) & (snaps.offense_snaps > 0)]
n0 = len(snaps)
snaps = snaps.merge(ids, left_on="pfr_player_id", right_on="pfr_id")
print(f"RB snap rows {n0}, matched to player ids {len(snaps)}")
st = load("stats_player_week")[["season", "week", "player_id", "carries", "rushing_yards"]]
g = snaps.merge(st, left_on=["season", "week", "gsis_id"], right_on=["season", "week", "player_id"], how="left")
g[["carries", "rushing_yards"]] = g[["carries", "rushing_yards"]].fillna(0)  # on the field, no touches

inj = load("injuries").drop_duplicates(["season", "week", "gsis_id"], keep="last")
inj["prac"] = inj.practice_status.str.extract(r"^(Did Not|Limited|Full)")[0].replace("Did Not", "DNP")
g = g.merge(inj[["season", "week", "gsis_id", "report_status", "prac"]], on=["season", "week", "gsis_id"], how="left")
g["listed"] = g.prac.notna() | g.report_status.isin(["Questionable", "Doubtful", "Out"])

sched = pd.read_parquet(f"{D}/games.parquet")[["game_id", "home_team", "spread_line", "total_line"]]
g = g.merge(sched, on="game_id", how="left")
g["fav"] = np.where(g.team == g.home_team, g.spread_line, -g.spread_line)  # + = favored

g = g.sort_values(["gsis_id", "season", "week"]).reset_index(drop=True)
by = g.groupby(["gsis_id", "season"])
for new, col in [("b_car", "carries"), ("b_yds", "rushing_yards"), ("b_snap", "offense_pct")]:
    g[new] = by[col].transform(lambda s: s.shift().rolling(6, min_periods=1).mean())
g["n_prior"] = by.cumcount()

g["ok_backup"] = ~g.report_status.isin(["Questionable", "Doubtful", "Out"])
tm = g.groupby(["game_id", "team"])
g["healthy_backup"] = tm.ok_backup.transform("sum") - g.ok_backup > 0

# Lead back is picked from every back with form, before knowing who suits up: compare
# with each team's most recent form of backs who did not play this week.
hist = g[["season", "week", "team", "gsis_id", "carries"]]
lead = []
for (s, t), h in hist.groupby(["season", "team"]):
    for w in sorted(h.week.unique()):
        past = h[h.week < w].groupby("gsis_id").carries.apply(lambda c: c.tail(6).mean())
        if len(past):
            lead.append((s, w, t, past.idxmax()))
lead = pd.DataFrame(lead, columns=["season", "week", "team", "gsis_id"])
d = g.merge(lead, on=["season", "week", "team", "gsis_id"])
d = d[(d.n_prior >= 3) & (d.b_car >= 8)].dropna(subset=["fav", "total_line"]).copy()

d["grp"] = np.select(
    [(d.report_status == "Questionable") & d.prac.isin(["Limited", "DNP"]),
     (d.report_status == "Questionable") & (d.prac == "Full"),
     ~d.listed, d.report_status.isna() | (d.report_status.astype(str).str.strip() == "")],
    ["Q+Lim/DNP", "Q+Full", "Unlisted", "Listed, no tag"], "other")

for y in YEARS:
    m = smf.quantreg("rushing_yards ~ b_yds + b_car + b_snap + fav + total_line",
                     d[(d.season != y) & (d.grp == "Unlisted")]).fit(q=.5)
    d.loc[d.season == y, "line"] = m.predict(d[d.season == y])
d["under"] = d.rushing_yards < d.line
d["dsnap"] = 100 * (d.offense_pct - d.b_snap)
d["dcar"] = d.carries - d.b_car
d["dyds"] = d.rushing_yards - d.b_yds
d["resid"] = d.rushing_yards - d.line
d["era"] = np.select([d.season <= 2022, d.season <= 2025], ["2020-22", "2023-25"], "2026")
d["big"] = d.fav.abs() >= 7
q = d.grp == "Q+Lim/DNP"


def row(name, x):
    if not len(x):
        return print(f"{name:32s} n=0")
    lo, hi = binomtest(int(x.under.sum()), len(x)).proportion_ci(method="wilson")
    print(f"{name:32s} n={len(x):4d}  snap {x.dsnap.mean():+5.1f}pt  carries {x.dcar.mean():+5.1f}  "
          f"yds {x.dyds.mean():+6.1f}  vs line mean {x.resid.mean():+5.1f} med {x.resid.median():+5.1f}  "
          f"under {100*x.under.mean():4.1f}% [{100*lo:.0f}-{100*hi:.0f}]")


print("\nBY LISTING, all seasons")
for k in ["Unlisted", "Listed, no tag", "Q+Full", "Q+Lim/DNP"]:
    row(k, d[d.grp == k])
row("  Q, Limited", d[q & (d.prac == "Limited")])
row("  Q, DNP", d[q & (d.prac == "DNP")])
print("\nBY ERA (2023-25 is where the rule was found; the others are untouched)")
for e in ["2020-22", "2023-25", "2026"]:
    for k in ["Unlisted", "Q+Full", "Q+Lim/DNP"]:
        row(f"{e} {k}", d[(d.era == e) & (d.grp == k)])
untouched = d.era != "2023-25"
row("untouched Unlisted", d[untouched & (d.grp == "Unlisted")])
row("untouched Q+Lim/DNP", d[untouched & q])
print("\nSPREAD FILTER (either way)")
for nm, mask in [("all", d.season > 0), ("untouched", untouched)]:
    for b, lab in [(True, "7+"), (False, "<7")]:
        row(f"{nm} Q+Lim/DNP {lab}", d[mask & q & (d.big == b)])
        row(f"{nm} Unlisted {lab}", d[mask & (d.grp == "Unlisted") & (d.big == b)])
row("full rule: 7+, healthy backup", d[q & d.big & d.healthy_backup])
print("share of Q+Lim/DNP games with a healthy backup active:", round(d[q].healthy_backup.mean(), 3))
row("Q+Lim/DNP under 25% of snaps", d[q & (d.offense_pct < .25)])
row("Q+Lim/DNP, 25%+ of snaps", d[q & (d.offense_pct >= .25)])

print("\nDIFFERENCE vs UNLISTED (standard errors clustered by player)")
for nm, x in [("all", d), ("untouched", d[untouched]), ("2023-25", d[~untouched])]:
    x = x[x.grp.isin(["Unlisted", "Q+Lim/DNP"])].assign(
        t=lambda z: (z.grp == "Q+Lim/DNP") * 1, b=lambda z: z.big * 1, u=lambda z: z.under * 100.)
    for y in ["dsnap", "dcar", "resid", "u"]:
        f = smf.ols(f"{y} ~ t", x).fit(cov_type="cluster", cov_kwds={"groups": x.gsis_id.astype("category").cat.codes})
        ci = f.conf_int().loc["t"]
        print(f"{nm:10s} {y:6s} {f.params['t']:+6.2f}  95% CI {ci[0]:+.2f} to {ci[1]:+.2f}  p={f.pvalues['t']:.3f}")
    f = smf.ols("u ~ t*b", x).fit(cov_type="cluster", cov_kwds={"groups": x.gsis_id.astype("category").cat.codes})
    print(f"{nm:10s} extra under rate from 7+ spread: {f.params['t:b']:+.1f} pts, p={f.pvalues['t:b']:.3f}")

print("\nHOW FAR WOULD A BOOK HAVE TO CUT THE STAND-IN LINE? under rate of Q+Lim/DNP after a cut")
for c in [0, .05, .1, .15, .2, .25, .3]:
    x = d[q]
    print(f"  cut {c:4.0%}: {100*(x.rushing_yards < x.line*(1-c)).mean():.1f}%   mean line {(x.line*(1-c)).mean():.1f}")
print("\n2026 qualifying games")
print(d[q & (d.season == 2026)][["week", "team", "player", "prac", "fav", "b_snap", "offense_pct", "b_yds",
      "line", "rushing_yards", "under"]].sort_values("week").round(2).to_string(index=False))
