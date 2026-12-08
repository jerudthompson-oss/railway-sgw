# Tools and connectors: who does what

Checked December 2026 against what is actually connected to this account.

## 1. Connectors in place, and each one's job

| Connector | Status | Job on this project | Do not use it for |
|---|---|---|---|
| **Claude Code (cloud session)** | Running | All code, tests, git, deploy config | Fetching ESPN through workarounds once the session runs on the `railway-sgw` environment |
| **Cloud environment `railway-sgw`** | Saved, allows ESPN | Run real-data tests here (ESPN allowed) | – |
| **TinyFish** | Connected, $6.26 wallet | Pages Claude's network can't reach or that need a real browser: competitor teardowns, App Store review pulls, a monitor on Linemate/Outlier feature pages (~$0.005 a check), capturing a competitor's network calls for study (~$0.016 a step) | Routine ESPN data |
| **Gemini (Composio)** | Connected | Logo, app icon, social images (Nano Banana Pro); "why this prop" notes (Flash for volume, Gemini 4 Neon for reasoning); screenshot critique and second-opinion code review | Core stats math (the engine does that) |
| **Composio catalog** | Via Gemini connector | Gateway to Neon (database), Sentry, PostHog, Vercel and others without new installs | – |
| **Zapier** | Connected | Scheduled distribution: daily "Tonight's best" to email, Telegram, Discord, X | App logic |
| **Google Sheets** | Connected | Track-record ledger until Neon is live; your settings sheet (thresholds, featured props) | Long-term data |
| **Google Drive** | Connected | Brand assets, screenshots, exported docs | Code |
| **Gmail** | Connected | Daily digest sending, beta-tester outreach | – |
| **Google Calendar** | Connected | No role. Leave it out. | – |
| **Artifacts / Docs** (Claude) | Built in | Live mockups to review on your phone before deploys; this plan as a shared page | – |
| **Scheduled tasks** (Claude) | Built in | Nightly grading of yesterday's cards; weekly recap draft | – |

## 2. To add

### (a) To make it the best
| Add | Why | Cost |
|---|---|---|
| **The Odds API key** | Real lines and prices, price comparison, edge. The largest product gap. | Free 500 credits/mo; paid from ~$30/mo |
| **Neon Postgres** (Composio) | Track record, permanent box-score cache, accounts, picks across devices | Free tier |
| **Sentry** | Errors from real phones | Free tier |
| **PostHog** | Which props and features people use | Free tier |
| **Injury feed** (ESPN injuries endpoint; nflverse for NFL) | Fixes complaint #2 and powers with/without filters | Free |

### (b) To get it done faster
| Add | Why |
|---|---|
| Move this session to the **railway-sgw** environment | Real ESPN data, no TinyFish spend |
| Allow hosts: `a.espncdn.com`, `site.web.api.espn.com`, `api.the-odds-api.com`, `linemate.io` | Logos and headshots, player game logs, odds, competitor study |
| **Railway token** | Claude deploys, reads logs and fixes without relaying errors |
| **Vercel** | A preview link per change to the new front end |
| **Parallel Claude sessions** | Front end and backend built at the same time |

## 3. GitHub open-source stack

| Layer | Tool | Job |
|---|---|---|
| Framework | **Next.js** | Fast first load; a page per player and prop for search engines |
| Styling | **Tailwind CSS** | One system for spacing, color, type |
| Components | **shadcn/ui** on **Radix** | Accessible tabs, menus, dialogs, tooltips |
| Type | **Geist** | Sharp type with even-width numbers |
| Icons | **Lucide** | One icon set |
| Motion | **Motion** | Card reorder, count-ups, panel slides |
| Phone panel | **Vaul** | Native-feeling swipe-up detail sheet |
| Toasts | **Sonner** | "Added to My Picks" |
| Charts | **Apache ECharts** | Line-vs-games bars, distributions, calibration chart |
| Tables | **TanStack Table** + **TanStack Virtual** | Sortable game logs; thousands of cards without lag |
| Data | **TanStack Query** | Instant pages, quiet background refresh |
| URL state | **nuqs** | Shareable filter links |
| Search | **cmdk** | ⌘K jump to any player or prop |
| API | **FastAPI** | Typed Python API over the existing engine |
| Install / offline | **Serwist** | Add to home screen |
| Mobile apps | **Capacitor** | iOS and Android from the same code |
| Quality | **Playwright**, **Lighthouse CI** | Click-through tests, speed budget |
| Team data | ESPN logos, colors, headshots; **nflverse-data**; **sportsdataverse** | Real team identity |

Avoid: glow/animated-background kits (Aceternity, most of Magic UI) and
gradient templates; they are the "AI-built" look.
