# Roadmap

Each phase ends with something you can open on your phone. "Who" names the
connector or tool that does the work (see 03_tools_and_connectors.md).

## Phase 0 — Foundations (now, ~1 session)
| Task | Who | Done when |
|---|---|---|
| Reorganize repo, docs, project map | Claude Code | ✅ this commit |
| Move session to `railway-sgw` env; allow logo, odds, game-log hosts | You approve, Claude | ESPN reachable from the session |
| First real-data run of the current backend (NBA, NFL, CFB) | Claude Code | Trends built from live ESPN; numbers spot-checked against ESPN pages |
| Deploy current version on Railway (`APP=props_lab`) | You or Railway token | Public URL loads |

## Done since the plan
- Splits layer, roles (your cfb_research depth definition), timeslots, rest, Alt Ups tab and detail.
- Projections model, NFL and NBA (backend/projections.py): an outcome distribution per player and market,
  calibrated chance at every line and alt rung, fair price, edge against real book prices, a Model report
  (walk-forward backtest vs hit rates, calibration chart) and a live ledger that saves every pre-game
  projection and grades it after the box score posts.

## State of the art: beyond Outlier
Order of work; pro leagues first, then college.
1. Projections + graded track record — **done for NFL/NBA**. Next: college football and college
   basketball (same engine; needs college position rates and more prior weight for small samples).
2. Value on alt lines — works once ODDS_API_KEY is set; needs the paid plan's alternate markets.
3. Usage redistribution when a starter is out (injury feed, then share the vacated carries/targets/minutes).
4. Live alerts (cfb_live + Q1 carryover research).
5. Same-game parlay pricing by simulating whole games with correlated players.
6. Plain-English research assistant with backtests.
7. Bet tracker with closing-line value.

## Phase 1 — Look and feel (1–2 sessions)
| Task | Who |
|---|---|
| Brand: name check, logo, icon, OG image | Gemini (Nano Banana Pro) |
| New front end: Next.js + Tailwind + shadcn/ui + Geist | Claude Code (session A) |
| Team colors, logos, headshots on every card | Claude Code |
| One card per player (+N more props), "Tonight's best" board, games scoreboard strip | Claude Code |
| Last-10 green/red strip on cards; full multi-season strip in detail | Claude Code |
| Drag-the-line slider; "last vs OPP" chip | Claude Code + ECharts |
| ⌘K search, swipe-up detail sheet (Vaul), tablet two-pane layout | Claude Code |
| Freshness stamp on every card | Claude Code |
| Preview links per change | Vercel |

## Phase 2 — Trust (the differentiator) (1–2 sessions)
| Task | Who |
|---|---|
| FastAPI over the engine | Claude Code (session B, parallel to phase 1) |
| Neon database: games, cards, results | Composio → Neon |
| Nightly grading job; public track record + calibration chart | Claude scheduled task + ECharts |
| Conflict flags (bad matchup, short sample, falling minutes) | Claude Code |
| Real lines and prices, edge, price comparison | The Odds API |
| Gemini "why this prop" notes on top cards | Gemini Flash / 4 Neon |

## Phase 3 — Depth (2–3 sessions)
| Task | Who |
|---|---|
| Injury feed; with/without-teammate filter | Claude Code |
| Context filters: rest, spread, total, prime time, division | Claude Code |
| Prop "systems" builder (position-wide rules with backtest) | Claude Code |
| 1Q / 1H markets from play-by-play | Claude Code |
| More leagues: NHL, MLB, WNBA | Claude Code |

## Phase 4 — Launch and grow
| Task | Who |
|---|---|
| Accounts, saved picks across devices | Better Auth + Neon |
| Install to home screen; iOS/Android builds | Serwist, Capacitor |
| Error and usage monitoring | Sentry, PostHog |
| Daily "Tonight's best" posts and digest | Zapier + Gemini images + Gmail |
| Discord community | You |
| Free core; Plus tier at or under Linemate's price | Stripe (later) |

## Ground rules
- Prop Lab is an original product: no competitor names, logos, copy or data in the app.
- Data comes from public sources (ESPN, licensed odds feed), not competitors' APIs.
- Research only, 21+ where legal, responsible-gambling notice everywhere.
