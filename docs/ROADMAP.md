From Abhi — THE ATP ROADMAP: one common file for the whole project (English). Save it as docs/ROADMAP.md and keep it current.

## Why this file exists
- ATP has 21 owner orders (README rows 0–21). Most of them are "partial", and about 20 features sit behind flags that are OFF or "unfinished".
- Work has been spread over too many items at once. The owner cannot see one finished product, and tokens are spent re-reading long orders and long reports.
- This file is the ONE plan. It does not replace or rewrite any owner order: it puts them in order, defines "done", and limits how much runs at once.

## Rules (binding; add them to DECISIONS)
- **R1. One plan.** Every task belongs to a roadmap item below (an ID such as P1-3). A new owner instruction is placed into this file (a new item or a change to one), in the same turn it is recorded in INBOX. Nothing is built outside the roadmap.
- **R2. Finish before start.**
  - At most 5 build items "in progress" at a time, over all sessions (owner 26 Oct; was 3) (plus fixes the owner asks for).
  - An item is "done" only when ALL of these hold:
    - it is merged;
    - its flag is ON in production (or the owner has decided it stays OFF);
    - it is deployed;
    - its user journey is checked on the real site with screenshots;
    - the owner has given ✅.
- **R3. Phases in order.** Phase 2 does not start until Phase 1 is done, except for items marked "parallel".
- **R4. Status lives here.** The status table below is the only status list. README rows keep their history and point to the roadmap IDs. The session updates the table in every PR that changes a status.
- **R5. Token-saving way of working:**
  - At the start of a task: read CLAUDE.md, this file, and ONLY the section of the order the item points to. Never re-read whole order files or old reports.
  - Use short reports in this shape:
    - (1) "Roadmap: changed items" — ID, old → new status, one line each;
    - (2) what the owner must decide (max 3, each with a default);
    - (3) the deploy line + migration yes / no.
    - No step-by-step narration, no test-count lists, no repeated background.
  - Screenshots go in ONE comparison page per milestone, not per PR.
  - Questions are batched; each one has a default; the work continues.
  - Parallel agents write only to their own folders (no overwriting of shared results).
- **R6. Unfinished flags.** Every flag in flag_catalog.py marked "unfinished" gets one of three fates in P2-1: finish it (an item with a date order), keep it OFF and hidden (with the reason), or remove it from the user's view. No half-built feature stays visible to a user.

## The goal of ATP v1 (what "a working product" means)
A trader signs in on https://aialgodesk.tech and can do all of the following on PAPER, with real broker data, on desktop and phone, with nothing confusing on screen:
- **J1 Start:** sign in → connect his Upstox (own app) → Today opens with his ready-made information (market, his P&L, what needs him).
- **J2 Read the market:** charts (both-axis scroll, Reset), option chain with charts, watchlists (system + own).
- **J3 Get signals:** pick a ready strategy or template → signals arrive (screen + Telegram) → Approve → paper trade → Positions → exit → Journal → Performance.
- **J4 Trade by hand:** the Terminal (T1–T3): chart / chain / ticket, spot or premium exits, group exits, Exit all.
- **J5 Ask the Copilot:** one key pasted once → Copilot answers about his positions and risk (never places orders).
- **J6 Stay safe:** his own risk limits (OFF until set), kill switch, exits never blocked.
- **J7 Get help:** page tours, help centre, plain words everywhere.
- **J8 Run safely:** backup off-site, monitoring, safe deploys, privacy (DPDP) — the owner can sleep.
LIVE stays OFF (the owner's switch). Marketplace, public API, self-signup and payments come last (Phase 5).

## Phases and items

### Phase 1 — Finish what is in flight (now)
| ID | Item | Source | Done when |
|---|---|---|---|
| P1-1 | Colour v2 merged + ON | row 18 Part 3, #447 | merged, deployed, ✅ given (24 Oct) |
| P1-2 | Risk limits OFF by default (TT-12) | #494 | merged + deployed; the org min R:R handled in P1-2b |
| P1-2b | Org-level min R:R 1.2 OFF (no unstated rule), backtest parity | TT12-4 | merged with parity tests |
| P1-3 | Trader pack + day-one trader test (J1, J3) | row 19, #470 | the day-one test passes on production with screenshots; universe sync ON |
| P1-4 | One chart core + both-axis scroll / Auto / Reset / Latest (J2) | row 18 Parts 1–2 | every chart page uses the core; gesture tests; phone recording |
| P1-5 | Data hub ON (live prices everywhere) | row 20 Part 1 | flag `data_hub` ON in production; API-call numbers before / after |
| P1-6 | Terminal T1 → T2 → T3 (J4) | row 21 | `terminal` ON after the owner's ✅ on screenshots |
| TERM-2 | Terminal rebuild (owner 30 Oct "not up to the mark"): context bar, panels = the app's own components linked by one symbol + expiry, layouts (Option seller / Quick trade, phone tabs), R1 roll / R2 what-if / R3 strike-to-area / R4 margin pair, text; supersedes the Terminal parts of CT-1 and P1-6 / P4-1 / P4-2 | ATP_ORDER_TERM2.md, docs/design/TERM2.md | one PR per step; phone 390 + tablet 820 + desktop, dark + light, one comparison page per step; full-flow proof; owner ✅ |
| CP-UX | Copilot redesign (owner 30 Oct "confusing, too much theory"): CU1 data fixes + CP1 reader, CU2 screen 1, CU3 answer card, CU4 one Copilot, CU5 no-key state, CU6 kept conversation, CU7 hide OFF jobs | ATP_ORDER_CP_SB_UX.md, docs/design/CP_SB_AUDIT.md | first report; one PR per group; phone 390 dark + light + desktop comparison page per PR; owner ✅ |
| SB-UX | Strategy builder as one stepped flow: SU1 start, SU2 market, SU3 entry blocks, SU4 exit & risk (DEF-0), SU5 result card, SU6 start on paper, SU7 advanced, SU8 copy | ATP_ORDER_CP_SB_UX.md, docs/design/CP_SB_AUDIT.md | as CP-UX |
| CT-1 | Charts + Terminal consolidation: one component per kind linked by symbol (Terminal parts built in TERM-2; Charts-page parts C1, C2, C4, C6, C8-C10, L1, L3 here) | ATP_ORDER_CT_1.md, docs/design/CT_AUDIT.md | first report; one PR per group; phone 390 + tablet 820 + desktop comparison page per PR; owner ✅ |
| REV-1 | Full ATP review (owner 30 Oct): High H1-H5, then every Medium page by page, then Low; live-check items fixed only when proved | docs/reviews/ATP_FULL_REVIEW.md, docs/design/REV1_PLAN.md | every finding fixed or closed with proof; owner ✅ on the M1-M3 comparison pages |
| PROSE-1 | Hide theory / explanation text on every ui_v2 page: subtitles + intros behind the title ⓘ, card / field explanations in Details, CI AST guard | docs/reviews/PROSE_INVENTORY.md | guard green; owner ✅ on the before / after page; deployed |
| PROSE-2 | Broker-clean (owner 3 Dec, supersedes PROSE-1's Details): remove theory / guideline / explanation text from every ui_v2 page (Details included); keep labels, numbers, buttons, status, errors, one-line empty states, confirm text, legal lines, existing (?) hints; no text discloses the method | INBOX 3 Dec, DECISIONS 3 Dec | phone 390 before / after comparison page (Today, Terminal, Basket, Option chain analysis, Settings); guard; owner ✅ |
| OPS-SHARE | done (owner ✅ 5 Nov: deployed 5a58c24, health OK, BagMitra served from /etc/atp/caddy-sites) | Caddy imports other projects' site files from the host + shared network; owner moves the BagMitra block out of the tracked Caddyfile, then deploys | claude/shared-caddy-sites |
| P1-6c | CX Combined stop-loss / target on positions (Terminal + My trades) | ATP_ORDER_CX_SX.md | CX1-CX7 tests pass; phone + desktop screenshots; owner ✅ |
| P1-6d | SX Strategy-level SL / target / trailing at entry (spread + basket tickets), same engine as CX | ATP_ORDER_CX_SX.md | SX1-SX8 tests pass; ticket + chip screenshots; owner ✅ |
| P1-7 | Smart execution ON | row 20 Part 7 (#474 merged) | flag ON; basket confirm step checked on production |
| P1-8 | WL1 Watchlists (J2): ready-made system lists (Indices, Index stocks, Sectors, F&O) + own lists, live prices, phone layout | handover item 4; INBOX 24 Oct | `watchlists` ON in production, the lists filled by the universe sync, a Watchlist entry on the phone bar, live prices checked on production; owner ✅ on screenshots |
| P1-B1 | BUG: chain shows contracts the ticket / basket cannot trade ("not in the instrument list yet") - master sync retried with back-off + start-up catch-up, on-demand refresh, honest text, IST expiry dates, next-expiry default on expiry days (setting), exits never need the master | INBOX 27 Oct | the same ticket and basket place on production on an expiry day; before / after phone screenshots; owner ✅ |
| SCR-FIX | Screener audit + fix pack: A data path (non-native intervals resampled, daily window, today's bar, last bucket, session budget, index volume, primary credential), B truthful results, C real chart + Telegram in place, D phone UI, E text + guards | ATP_ORDER_SCR_FIX.md | each item verified then fixed with a test; PROOF comparison page; owner ✅ |
| SCR-AUDIT | in progress (owner 13 Nov "Default yes"): the 9 BUG screens first, then the 13 PROBLEM ones | DECISIONS 9 Nov (M93) | one private report per screen with marked charts; findings listed; logic fixes as separate PRs; owner ✅ |
| M94 | Intraday pack: 12 intraday scanners + 10 intraday strategy templates (setup scanner + trigger + stop + exits, PAPER path) + 3 optional risk tools (default OFF); India rules I1-I5 | DECISIONS 10 Nov (M94) | tests per scanner / template / risk tool; proof: library list (390 + desktop), one template page, one scanner run, one PAPER trade; owner ✅ |
| M95 | Front door + link preview: link preview image and text (F1), login page as the front door (F2), read-only guest demo on EOD data (F3), video slot (F4), MR / HI / EN switch (F5), rules F6, marketing_site pages finished (F7) | owner 10 Nov | INBOX / DECISIONS 10 Nov (M95) |
| LIVE-1 | One live switch: audit every PAPER / LIVE gate and fold them into the single `live_trading` flag; when ON every order path offers PAPER and LIVE, the user chooses | owner 11 Nov (binding) | DECISIONS 11 Nov |
| M97 | Supply & Demand pack: zone detector (Z1), states (Z2), chart overlay (Z3), scanners (Z4), templates (Z5), style presets (Z6), Copilot facts (Z7) | owner 11 Nov | INBOX 11 Nov (M97) |
| M99 | Book-study scanners + templates: B0 audit, B1 shared primitives, P1 S&D upgrade, P3 VSA, P4 Wyckoff, P5 Fib + Elliott, P6 PA patterns, P2 Intraday upgrade, P7 risk options | owner 11 Nov | INBOX 11 Nov (M99) |
| COP-2 | Copilot: stale answers leave the screen (A), Read chart for any symbol (B), headline trend = card trend (C), EOD timing audit (D) | owner 11 Nov | INBOX / DECISIONS 11 Nov |
| COP-3 | Copilot: the answer's reading drawn on its chart and on "Open chart" (protected levels, last break, areas, trend legend; "ATP reading" toggle); empty nearest area as a plain line | owner 15 Nov | INBOX 15 Nov |
| CP-CHAT | Copilot chat feel: with an AI key the answer reads like a chat (no fixed section chips), no empty template sent as his message | owner 20 Nov | INBOX / DECISIONS 20 Nov (CP-CHAT) |
| TERM-CON | Terminal "Conclusion" panel: one panel for the Terminal's symbol + expiry that gathers chart structure / areas, OI regime and changes, his positions and risk, his orders and broker state, his own strategy signals and events into one view (agrees / conflicts, each line with source and time), optional AI summary on his own key in signal language | owner 20 Nov | INBOX / DECISIONS 20 Nov (TERM-CON); docs/plans/terminal-conclusion-PLAN.md |
| WS-FAST | Watchlist screens fast: saved results, no re-check while the market is closed, fewer broker calls (cached tails, 1h from 30-minute bars, daily from the NSE store), progress and final states | owner 15 Nov | INBOX / DECISIONS 15 Nov (WS-FAST) |
| SRV2 | Port the Trade bot "15M SRv2" AS IS (owner-only): P1 bot glue in atp-private behind a host adapter, P2 per-symbol settings under one button, P3 Vision chart -> Telegram card -> entry (human_confirm expiry), P4 entries and exits, P5 parity with a Trade replay + screenshots; LIVE built, OFF until the owner's words | owner 15 + 18 Nov | DECISIONS 18 Nov (SRV2); atp-private docs/SRV2_PORT_AUDIT.md |
| M96 | Terminal option chain: audit (A1), banner + OI-difference table on top (L1), order from the OI-difference table (O1), trader analysis features (N1), tests (T1) | owner 11 Nov | INBOX 11 Nov (M96) |
| DEF-0 | No platform defaults in order placement / risk: D1 RiskConfig all optional, D2 hard-coded capital, D3 hidden exits (AP-FIX AP7), D4 experience levels a user opt-in, D5 override multipliers, D6 ticket truth, D7 stop-loss source, D8 margin estimate, D9 My limits card, D10 migration (extends TT-12; merges AP-FIX AP4 / AP7) | ATP_ORDER_DEF0.md | first report per D-item; tests (no-settings user can place / Autopilot can enter; each setting applies; exits never blocked; PAPER = LIVE); CI grep guard; PROOF page; owner ✅ |
| UI-STD | UI standards audit fix pack: A1-A8 remove what no mainstream tool shows (+ user-string lint), B1-B13 standards floor (NN/g, WCAG 2.2 AA, Material, HIG); extends UX-11 / UX-11b / UX-14 / SCR-FIX | ATP_ORDER_UI_STD.md, UI_STANDARDS_AUDIT.md | first report per item; PR 1 = A, PR 2 = B1-B4, PR 3 = B5-B13; before / after page per PR; owner ✅ |
| UI-28 | Consolidated UI order (owner 28 Oct; supersedes UI-STD / UI-STD-C and the UI parts of UX-11, UX-11b, UX-14, Screener UI, Telegram in place, OI view, PX-1 P5/P6): U1 remove what no mainstream tool shows, U2 numbers first + logical colour, U3 standards floor, U4 palette, U5 Screener + chart + Telegram UI, U6 OI view in v2, U7 beyond the best; UI only | ATP_ORDER_UI_28OCT.md, UI_STANDARDS_AUDIT.md | first report per item; one PR per U group in order; comparison page per PR; final summary page with word counts + contrast table; owner ✅ |
| ADM-1 | Admin console in category groups (owner 30 Oct "too many controls, very confusing"): Controls split into groups, feature flags in finer folded categories with a status filter; UI only, nothing removed | INBOX 30 Oct | before / after page; owner ✅ |
| AP-FIX | Autopilot fix pack (owner 28 Oct; full text to be filed from the owner's message) - AP1 = AUD-V1; AP4 / AP7 merged into DEF-0 | ATP_ORDER_AP_FIX.md (stub) | as its order says |
| CP-FIX | Copilot fix pack (owner 28 Oct; full text to be filed from the owner's message) | ATP_ORDER_CP_FIX.md (stub) | as its order says |
| OI-V2 | OI banner v2 (owner 28 Oct; full text to be filed) - the regime hysteresis gap is AUD-V5 | ATP_ORDER_OI_V2.md (stub) | as its order says |
| PX-1 | Prices everywhere / after hours (owner 28 Oct; full text to be filed) - P1 = AUD-V2 | ATP_ORDER_PX_1.md (stub) | as its order says |
| AMW-BOT | AMW A1 chart-analysis engine as a trading bot: ON by default in PAPER, its analysis drawn automatically on the live chart, only the indicators its strategy uses (owner 2 Dec) | ATP_ORDER_AMW_A1_BOT.md; plan docs/plans/AMW-BOT-PLAN.md | Part A (atp-private provider + parity) and Part B (loader, bot on the runner, chart layer, bot page) merged; flag decided; deployed; owner ✅ on the live chart |
| AMW-DIAG | AMW A1 coded engine fix: diagonals where the impulse rule fails, still-extendable largest structure kept ambiguous, running-flat down-weight at every position, same reading list as SRv2 (owner 14 Dec) | trade-data handover/amw_ew/AMW_ENGINE_FIX_missing_diagonal.md | the case + mirror in the answer keys; G0 golden / holdout + plugin tests green; before / after charts; plugin version + CHANGELOG; skill zip rebuilt; owner ✅ |
| AMW-FALLBACK | AI unavailable (credit out / error) never stops AMW A1: the engine read becomes the read of record, drawn on the chart and sent to Telegram tagged ENGINE READ (AI unavailable), correction + upload kept, PAPER trading continues on it (owner 15 Dec) | INBOX 2026-12-15 | credit-out simulated in tests and on the real site: engine layer tagged on the chart, one Telegram album + one alert, PAPER entry tagged source=engine, recovery to a FULL vision read; owner ✅ |
| AMW-PARITY | The AMW A1 engine follows the Vision prompt's decision steps: no "range", live tradeable areas only, correction pattern + commitment candle (RSI gate), READY / WAIT as the prompt defines, 15m plan / 5m trigger, chart draws only the plan (owner 15 Dec, PAR-D1..D5) | INBOX 2026-12-15 | golden cases unchanged; before / after charts on real NIFTY; owner ✅ |
| AMW-SELFREVIEW | Coded engine self-review mirroring the prompt's REVIEW R1-R10 (rules, labels, areas, plan consistency, chart lint, nothing invented) with an automatic FIX and a "Review: PASS / FIX" line; plus a report card of past reads (measures only, never changes rules); then an AI reviewer of the engine read, built after the engine work (owner 15 Dec) | INBOX 2026-12-15 | built after AMW-PARITY; tests + before / after proof; owner ✅ |
| BOT-VISION | A Vision button on each bot: the bot's logic drawn on the chart, the chart to the AI (his own key), the AI-annotated chart and his bot's plan on Telegram (owner 2 Dec) | plan docs/plans/BOT-VISION-PLAN.md (approved 2 Dec "Go ahead"; building V1) | V1-V4 merged behind `bot_vision_button`; deployed; owner ✅ on one real bot |
| AMW-VISION | AMW A1 vision analyst (owner order 14, 5 Dec): the vision model does the Elliott analysis, marking and Marathi report; code fetches candles, renders clean bar-numbered charts (1D context + AMW A1 timeframes) + OHLC table, calls the model with the private prompt / references (AMW_VISION_DIR), parses JSON mechanically, draws exactly what it returns, sends one Telegram album + report; coded engine in shadow | order text private (trade-data handover/amw_ew/ATP_PROMPT14_amw_vision_analyst.md) | V0 audit; build merged; V6 proof (6 cases x 3 runs) APPROVED by the owner; Telegram sends switched on; owner ✅ |
| TODAY-GIFT | owner 7 Dec "Gift nifty joda, vix vhya right side la": the Today market card adds GIFT NIFTY (the organisation's Upstox session, Upstox global instrument; "-" without one) and moves INDIA VIX to the right (phone 2 x 2, desktop one row of four) | build PR; deployed; owner ✅ on the real site | claude/today-gift-nifty |
| INV-A | merged #1300 (delivery % + trades, migration), #1301 (T9 correction / deeper fall screen), #1302 (theme lists), #1303 (sector up-share change vs the last report), #1304 (study PDF: results + news); #1305 (`atp.sh delivery-backfill`) in CI; waits for deploy + migration + backfill + owner check | owner runs the deploy block with `delivery-backfill`; check on the real site | #1300-#1305 |
| VP-OI | in progress: audit done (Trade tradingview_chart.py profile -> ATP layers; OI through the broker candle path) | build + tests + screenshots | - |
| CP-AMW | merged #1311 (engine reading card); waits for deploy + owner check | AMW A1 card in the reader + tests + screenshots | - |
| CP-AMW-AI | in progress: the AI read option (owner 13 Dec "keep both"): the vision analyst's stored plan + a Read button in the AMW A1 card | build + tests + screenshots | - |
| TPL-CLEAN | in progress: Step 0 APPROVED 14 Dec; Steps 1-5 building (one PR per step); card names per NAMES, grouping by what the template does (not by book) | Steps 1-5 merged | - |
| SCR-CLEAN | in progress: Step 0 APPROVED 14 Dec; Steps 1-6 building (one PR per step) | Steps 1-6 merged | - |
| NAMES | waiting: built inside TPL-CLEAN Step 3 and SCR-CLEAN Step 2 (plain names, grouping by what it does, details panel, name-check test) | both libraries renamed | - |
| SIGNUP | in progress: Step 0 APPROVED 14 Dec; building behind ui_v2 (migration: yes) | built + tests + screenshots | - |
| AI-KEY | in progress: audit of every AI feature on Basic with the user's own key; "Connect your own AI key" message; live flag state per organisation | built + tests + screenshots | - |
| CAPTCHA | in progress: CSP PR; Turnstile widget + server checks on the auth forms | merged + tests + screenshots | - |
| CLOSE-MSG | in progress: one message per multi-leg close, severity by problem not by P&L sign | merged + tests + Telegram proof | - |
| SLIP-ZERO | in progress: Step 0 APPROVED (14 Dec); building 1 (Closed today cards), 2a-2c (ticks only, one pass, PAPER bid/ask fill), 4 (broker / market label); backstop OFF | merged + tests + phone / desktop screenshots + a PAPER combined exit with software delay ~ 0 | - |
| PREM-FLOOR | folded into EXIT-ONLY (14 Dec) | - | - |
| EXIT-ONLY | in progress: Step 0 APPROVED (14 Dec); final scope 14 Dec: remove premium floor / ceiling + stand-in + whole-basket rule + AI 50/150 prefill; expiry exit to 15:30; keep Vision / strategy targets / opt-ins; stacked on SLIP-ZERO | merged + tests + a PAPER spread whose hedge decays to near zero and nothing closes | - |
| LIVE-STREAM | PR #1332: cause found (byob on -> org stream off; tick pass read only the org stream) - fix in CI | merged + ticks seen on the owner org + tick-pass judging | - |
| STREAM-ALERT | in progress: drop detection (0 ticks in market hours / resolve error / expired token) -> Telegram + app alert, retry, top-bar state | merged + tests + screenshots | - |
| TICK-FIX | in progress (URGENT, own PR, before EXIT-ONLY): F&O tick size units from the broker file; deployed before any LIVE stop order | merged + deployed | - |
| EXIT-LIMIT | queued: LIVE exits (stop, combined stop, target) as a marketable limit with his own buffer, re-priced until filled | merged + tests | - |
| RES-RANGE | queued: My trades > Results gets the Orders period control; every figure names its period | merged + screenshots | - |
| VL-GAP | queued: a gap beyond the plan area = confirmed break -> LOCAL read within the daily caps | merged + tests | - |
| CO-SMTP | queued: privacy page note - the support e-mail works only after mail (SMTP) is set up | merged + screenshot | - |
| ORD-RANGE | in progress: Orders tab today by default + date range + exact server counts; Results / Money period check | merged + tests + phone / desktop screenshots | - |
| LIVE-CHART | in progress: Step 0 cause (code + owner read-only server command); build 1-3 started; item 4 after the cause | merged + tests + GIF + phone / desktop screenshots | - |
| CH-EW | Elliott wave drawing tools (impulse, correction, triangle, combinations) with settings (degree, colour, line, labels, magnet) + a chart screenshot (download / copy / share) on every v2 chart (owner 8 Dec) | INBOX 8 Dec; DECISIONS 8 Dec (CH-EW) | merged; deployed; drawn and screenshotted on production (phone + desktop); owner ✅ |
| INV-A | Investing repo ideas into ATP, in order (owner 12 Dec "finish all"): (1) delivery % + number of trades kept from the full bhavcopy; (2) correction-vs-fall screen template, every number a user setting; (3) theme watchlists (11 baskets); (4) sector breadth change vs the previous report; (5) per-stock PDF report | INBOX / DECISIONS 12 Dec; docs/research/INVESTING_AUDIT.md | merged; deployed; checked on production (phone + desktop); owner ✅ |
| VP-OI | Volume profile + OI profile on the Charts page, ported from the Trade chart (owner 13 Dec) | INBOX / DECISIONS 13 Dec | merged; deployed; checked on production (phone + desktop); owner ✅ |
| CP-AMW | AMW A1 in the Copilot chart reader (owner 13 Dec) | INBOX / DECISIONS 13 Dec | merged; deployed; checked on production (phone + desktop); owner ✅ |
| CP-AMW-AI | The AI read with the owner's AMW A1 method as a second option in the Copilot AMW A1 card (owner 13 Dec "both")| INBOX / DECISIONS 13 Dec | merged; deployed; checked on production; owner ✅ |
| TPL-CLEAN | Strategy template library production grade and book-based: merges, book rules, legacy Library retired, evidence, tests (owner 13 Dec) | ATP_ORDER_TPL_CLEAN.md | Step 0 APPROVED; Steps 1-5 merged; deployed; Library checked on production (phone + desktop); owner ✅ |
| SCR-CLEAN | Find setups production grade and book-sourced: one screen per idea (Side filter), merges, sources on every screen, Template tab = book starting points, shared detectors with the templates, phone fixes, tests (owner 14 Dec) | ATP_ORDER_SCR_CLEAN.md | Step 0 APPROVED; Steps 1-6 merged; deployed; library checked on production (phone + desktop); owner ✅ |
| NAMES | Plain names for every scan and strategy template; source and classic term in the details panel only; grouped by what it does (owner 14 Dec) | ATP_ORDER_PLAIN_NAMES.md | name-check test; both libraries renamed; screenshots phone + desktop; owner ✅ |
| SIGNUP | Sign-up / access: one setting Closed / Code / Open, "Create account" always on the sign-in card, request access -> admin approve -> single-use invitation link -> own new organisation, beta codes as invitations, Google in each mode, CAPTCHA, mail state shown (owner 14 Dec) | ATP_ORDER_SIGNUP.md | Step 0 APPROVED; built behind ui_v2; tests; deployed; checked on production (phone + desktop); owner ✅ |
| AI-KEY | The platform AI key never available to users; every AI feature on the user's own key; plain "Connect your own AI key" message (owner 14 Dec) | ATP_ORDER_AI_KEY.md | merged; flag off on every other organisation (owner command); deployed; checked on production (phone); owner ✅ |
| CAPTCHA | Cloudflare Turnstile on sign-up, request access, social complete, forgot password, and sign-in after failures; CSP for the widget (owner 14 Dec) | ATP_ORDER_CAPTCHA.md | merged; keys in .env (owner); deployed; checked on production (phone + desktop); owner ✅ |
| CLOSE-MSG | One message per multi-leg close with every leg and the net values; no "[WARNING]" on a planned exit (owner 14 Dec) | ATP_ORDER_COMBINED_CLOSE_MSG.md | merged; deployed; a PAPER combined exit checked on Telegram + in app; owner ✅ |
| SLIP-ZERO | Closed positions with their stop ("Closed today" cards, slippage split software / fill / market); software share of slippage zero (fresh ticks only, all legs in one pass, PAPER bid/ask fill); LIVE exchange-side backstop as an owner setting (owner 14 Dec) | ATP_ORDER_SLIP_ZERO.md | merged; deployed; a PAPER combined exit with software delay ~ 0; phone + desktop screenshots; owner ✅ |
| EXIT-ONLY | A position closes only by the user's own stop-loss, his own target, or expiry at the market close; no exit AiAlgoDesk adds by itself; no premium floor / ceiling at all, not even as a setting (owner 14 Dec); a hedge leg has no own premium stop inside a structure; a single leg never closes a basket (owner 14 Dec) | ATP_ORDER_EXIT_ONLY.md | merged; deployed; PAPER spread proof; owner ✅ |
| LIVE-STREAM | Owner org publishes live ticks so charts and armed exits run on the tick pass (owner 14 Dec, #4) | DECISIONS 14 Dec | merged; deployed; ticks on the owner org; owner ✅ |
| STREAM-ALERT | Stream drop -> Telegram + in-app alert with reason, auto retry, state in the top bar (owner 14 Dec) | DECISIONS 14 Dec | merged; deployed; a drop seen alerted; owner ✅ |
| TICK-FIX | Tick size in rupees for F&O (owner 14 Dec, #5) | DECISIONS 14 Dec | merged; deployed before LIVE stops |
| EXIT-LIMIT | Exits as marketable limit + his buffer, re-priced until filled (owner 14 Dec, #6) | DECISIONS 14 Dec | merged; deployed; owner ✅ |
| RES-RANGE | Results period control, labelled figures (owner 14 Dec, #2) | DECISIONS 14 Dec | merged; deployed; owner ✅ |
| VL-GAP | Gap beyond plan area -> LOCAL read (owner 14 Dec, #13) | DECISIONS 14 Dec | merged; deployed |
| CO-SMTP | Privacy note until SMTP is set up (owner 14 Dec, #19) | DECISIONS 14 Dec | merged; deployed |
| PREM-FLOOR | (folded into EXIT-ONLY) "Premium floor" only for SOLD options (Rs 1 NIFTY / Rs 5 SENSEX, settings); never on a LONG leg, never a whole-basket close from a LONG leg (owner 14 Dec) | DECISIONS 14 Dec; INBOX 14 Dec | merged; deployed; a PAPER basket where a LONG leg never closes the basket; owner ✅ |
| ORD-RANGE | My trades > Orders: today by default; Today / Yesterday / This week / This month / Custom range in the URL; exact counts from the server; "Open now" tile; every count names its period (owner 14 Dec) | ATP_ORDER_ORDERS_RANGE.md | merged; deployed; checked on the site (phone + desktop); owner ✅ |
| LIVE-CHART | Chart never stuck on "Loading prices..." (reason + Retry); tick-by-tick forming candle with Live / Delayed chip on Terminal, Charts and phone; plan chip "No plan today - last <date>"; the missed daily vision read fixed (owner 14 Dec) | ATP_ORDER_LIVE_CHART.md | merged; deployed; live chart checked in market hours (GIF); owner ✅ |
| OPT-FIT | Option structures fitted to the AMW A1 reading (direction x IV state x days to expiry, strikes on AMW A1 levels), Conclusion panel section + the AMW A1 Telegram message, Approve -> multi-leg executor; NIFTY + SENSEX (owner 5 Dec, v2 supersedes v1) | ATP_ORDER_OPT_FIT_V2.md; queued after AMW prompt 12; P0 plan -> owner APPROVED before any code | P1-P5 merged behind `option_fit`; deployed; PAPER approvals from Telegram checked on the real site; owner ✅ |

### Phase AUD — Complete audit: verify -> grade -> differentiate (owner 28 Oct)
Order: V -> G1 -> T1-T3 -> G2 -> T4+; max 5 in progress; one PR per group. Source: ATP_ORDER_AUDIT_28OCT.md; evidence: docs/design/AUDIT_28OCT.md.
| ID | Item | Source | Done when |
|---|---|---|---|
| AUD-V1 | Autopilot decides on closed bars only (trim the forming bar) + parity test backtest == worker (= AP-FIX AP1) | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-V2 | Open P&L after hours from the stored mark ("last mark HH:MM"), counted as priced (= PX-1 P1) | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-V3 | VIX bands from the one shared table (ui/levels.ts vixLevel + LevelChip) | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-V4 | Discipline score: "n/a until a trade closes" at 0 closed; else "(N open · M closed)" | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-V5 | OI regime: structural flip (3 negative delta-diff + call OI up >= 2 %); OI_BANNER.md; owner's numbers as the test; Trade check | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-V6 | Text-budget guard reads leaf div / span text >= 15 words in cards | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-V7 | Repo hygiene: delete merged branches (+ on merge), semver tags, CHANGELOG.md + in-app What's new | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-G1.1 | DPDP: /api/me/export + /api/me/erase (grace, confirm, audit) + Settings -> Account | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-G1.2 | Legal placeholders (owner supplies fiduciary + grievance officer), 90-day SLA, runbooks/BREACH.md | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-G1.3 | Production: no /docs /openapi.json /redoc (or SUPER_ADMIN only); checked in the deploy health step | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-G1.4 | Browser error tracking (@sentry/react, PII scrubbed); email / phone redaction in JSON logs | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-G1.5 | Core Web Vitals: Lighthouse CI budgets + web-vitals RUM to /metrics | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-G1.6 | Dependabot / Renovate, ESLint + typescript-eslint, ruff I / UP / ASYNC, mypy on all of app | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-G1.7 | SEBI retail-algo readiness: owner Compliance page + signals-not-advice / RA boundary text (lawyer) | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-G2.1 | OpenTelemetry tracing + trace id in logs; N+1 profile of the top 5 list endpoints | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-G2.2 | Live prices end to end: broker WS -> SSE; remove the 60 s pollers; tick-age stale chip | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-G2.3 | Self-hosted fonts, strict CSP, preload; maskable icon + screenshots; iOS later | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-G2.4 | Activation metrics atp_activation_total{step} + admin funnel | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-G2.5 | Signed outbound webhooks + WhatsApp Business (owner: number) | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-T1 | My day in one card (position-aware brief) | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-T2 | Expiry-day & margin checklist (T-1 session) | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-T3 | Why no trade today timeline (BR-S1 log) | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-T4 | Paper report card (forward test) | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-T5 | Read this chart (Trade reader as a service) | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-T6 | Similar-setup recall + what the context said vs what happened (BR-M3 / BR-R1) | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-T7 | Cost-of-trading meter | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-T8 | Reliability promise: public status page, degradation banner, published SLOs | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |
| AUD-T9 | Pricing (owner decision; defaults in the order; lawyer check before charging) | ATP_ORDER_AUDIT_28OCT.md | first report (confirmed / not reproduced) in docs/design/AUDIT_28OCT.md; tests; before / after proof page; owner ✅ |

### Phase P2-F — Every feature 100% functional on production with real broker data (owner 25 Oct; before Phase 2 items)
Order: FN0 first (audit, no code), then FN1 -> FN7 as listed; max 3 in progress; one PR per item. Source: ATP_ORDER_P2F_FUNCTIONAL.md.
| ID | Item | Source | Done when |
|---|---|---|---|
| FN0 | Functional audit: every user-facing feature + flag -> works / partial / broken / hidden-unfinished, evidence, fix item (merged with the P2-1 flag audit) | ATP_ORDER_P2F_FUNCTIONAL.md | one table for the owner; nothing half-built visible (R6) |
| FN1 | Definition of done for every feature (e2e main journey, production with own broker data phone + desktop, (?) help, flag ON or removed, logs + alerts, no sev-1/2, plain errors) | same | written into WORKING_RULES + a per-feature checklist used by FN7 |
| FN2 | Indicator screener (Chartink-class: indicators, F&O OI/PCR, 1m-monthly, operators, crosses, n bars ago, AND/OR, multi-TF, math, universes, schedule, results actions, library, alerts, scan history) | same | FN1 checklist ticked on production |
| FN3 | Custom indicators: formula builder, validation, chart preview, personal library, usable in screeners + strategies, safe sandbox with limits | same | FN1 checklist ticked on production |
| FN4 | Indicator-based algo strategies: builder, options strikes + spreads, size from settings, SX exits, time windows as settings, ONE engine backtest = paper = live (parity), costs, metrics, forward test, logs, parallel, kill switches; LIVE behind owner's switch | same | FN1 checklist + parity test on production |
| FN5 | AI connectivity + AI-assisted decisions: own key + test connection, Copilot jobs end to end, plain words -> builder (review + save, never auto-run), signal explanation, AI call log + limits, clear errors; AI never touches orders | same | FN1 checklist ticked on production |
| FN6 | Live-automation compliance note (SEBI retail algo framework): what ATP does / misses / owner's steps (owner + lawyer before LIVE) | same | note delivered to the owner |
| FN7 | Proof per item: production screenshots phone + desktop with real data, short recording, e2e test name, FN1 checklist; chart reader hidden with an honest status until P5-1 | same | one proof page per item, owner ✅ |

### Phase 2 — Turn ON and prove what is already built (J3, J5, J7)
| ID | Item | Source | Done when |
|---|---|---|---|
| P2-1 | Flag audit: every "unfinished" flag → finish / keep OFF hidden / remove from view | flag_catalog.py, R6 | one table for the owner with a recommendation per flag; his answers applied |
| P2-2 | Copilot jobs 1–8 + own key + tools work end to end | row 5, row 6 | J5 checked on production |
| P2-3 | Strategy templates + idea library + wave templates usable from the Paper bot | rows 12, 13, 14 | a user adopts a template and gets signals (J3) |
| P2-4 | Daily rhythm (brief, pulse, wrap, weekly) ON | row 9 | Telegram + Dashboard card on production |
| P2-5 | Analyze a chart ON (beta) | row 10 | works with a vision key; strikes from his own settings only |
| P2-6 | Help centre + page tours complete | rows 6, 8 | J7 checked |
| P2-7 | Positions for options sellers + Performance page | row 20 Parts 2, 4 | J3 end (Performance) checked |
| P2-8 | Journal v2 (J1-J6): broker sync, chart image, spread view, plan vs actual; 20-second check-in; daily / weekly / monthly reviews; My proof; if-then plans + process goals; Telegram / e-mail; page tabs (extends app/journal + discipline_engine) | ATP_SESSION_JOURNAL.md | 3 PRs with tests + screenshots; owner ✅ on each; billing in P5-2 |
| UI-STD-C | UI-STD group C, beyond the best (C1-C7, UI only, behind flags; C8 stays UX-11b), one PR each | ATP_ORDER_UI_STD.md | each item's complaint link + screenshots; owner ✅ |

### Phase 3 — Production readiness (J8) — starts in PARALLEL with Phase 2
| ID | Item | Source | Done when |
|---|---|---|---|
| P3-1 | Off-site backup (R2) + restore drill | row 17 A1 | a restore was tested; owner task: the R2 bucket |
| P3-2 | Monitoring + alerts + health | row 17 | the owner gets an alert when the site or a worker is down |
| P3-3 | Safe deploys + rollback | row 17 | `atp.sh` rollback tested |
| P3-4 | Security + DPDP privacy | row 17 | checklist done; the lawyer items listed |
| P3-5 | Legal pages + SEBI groundwork | row 17, COMPLIANCE_IN.md | text from the lawyer (owner task) |
| TP-1 | F1 Pre-trade risk card on every order review (single, spread, basket) | ATP_ORDER_TRADER_PROTECTION.md | merged + flag decided + deployed + checked on production; phone + desktop screenshots; owner ✅ |
| TP-2 | F7 Naked-short warning (review + positions; warning only) | ATP_ORDER_TRADER_PROTECTION.md | merged + flag decided + deployed + checked on production; phone + desktop screenshots; owner ✅ |
| TP-3 | F3 Charges & slippage meter (per trade, per month) | ATP_ORDER_TRADER_PROTECTION.md | merged + flag decided + deployed + checked on production; phone + desktop screenshots; owner ✅ |
| TP-4 | F2 Personal rules guard (user-set, all OFF by default; exits always allowed) | ATP_ORDER_TRADER_PROTECTION.md | merged + flag decided + deployed + checked on production; phone + desktop screenshots; owner ✅ |
| TP-5 | F5 Alerts: zone entry, false / confirmed break, combined-SL distance (screen + Telegram / WhatsApp, confirm step) | ATP_ORDER_TRADER_PROTECTION.md | merged + flag decided + deployed + checked on production; phone + desktop screenshots; owner ✅ |
| TP-6 | F4 Auto journal + weekly review report | ATP_ORDER_TRADER_PROTECTION.md | merged + flag decided + deployed + checked on production; phone + desktop screenshots; owner ✅ |
| TP-7 | F6 Option-seller tools: what-if / stress, roll helper, adjustment information | ATP_ORDER_TRADER_PROTECTION.md | merged + flag decided + deployed + checked on production; phone + desktop screenshots; owner ✅ |
| TP-8 | F8 Copilot post-trade review from the journal (uses CP-V) | ATP_ORDER_TRADER_PROTECTION.md | merged + flag decided + deployed + checked on production; phone + desktop screenshots; owner ✅ |

### Phase 4 — The advanced terminal
| ID | Item | Source |
|---|---|---|
| P4-1 | Terminal T5 + T6 (algo panel, discipline tools) | row 21 |
| P4-2 | Terminal T4 (option-seller tools) + options what-if / stress test | row 21, row 20 Part 9.1–9.2 |
| P4-3 | Kotak Neo + Groww adapters (merged, live gated) → connect guides checked | row 20 Part 1B |
| P4-4 | Strategy control bar + profit ladder | row 20 Part 5 |
| P4-5 | Volatility / OI / participants analytics; chain history in use | row 20 Part 9.3–9.5 |
| P4-6 | GTT / OCO / ATO / iceberg / SIP | row 20 Part 7 |
| P4-7 | Sector heatmap | row 20 Part 3 |
| P4-8 | Market replay with the reader overlay + Terminal T7 | row 20 Part 10, row 21 |
| P4-9 | Position helpers (roll what-if) + AI risk questions | row 20 Parts 11–12 |

### Phase BR — Trading Brain (owner 28 Oct; starts only after BR-0)
| ID | Item | Source | Done when |
|---|---|---|---|
| BR-0 | Foundation gate: SCR-FIX, AP-FIX, CP-FIX, DATA-H backfill, P5-1 reader port passing its answer key - merged + deployed + checked | ATP_ORDER_TRADING_BRAIN.md | every listed item done; then the BR review (<= 25 lines) gets the owner's ✅ |
| BR-1 | Memory: M1 one shared reader, M2 episodes (extends journal capture J1), M3 similar-setup recall, M4 user method profile, M5 chat working memory | ATP_ORDER_TRADING_BRAIN.md | parity / isolation / no-look-ahead tests; recall examples with charts; owner ✅ |
| BR-2 | Reflection + calibration: R1 post-trade line, R2 weekly lessons as proposals, R3 reliability chart + Brier, R4 "I don't know" (>= 20 closed PAPER episodes) | ATP_ORDER_TRADING_BRAIN.md | reliability chart; proposals never auto-applied; owner ✅ |
| BR-3 | Second opinion + state + proactive: S1 setup state machine (parity), S2 pre-trade check, S3 for / against, S4 brief + alerts | ATP_ORDER_TRADING_BRAIN.md | byte-identical decisions on stored history; with / without comparison; owner ✅ |

### Phase BIZ — Business model (owner 14 Nov)
| ID | Item | Source | Done when |
|---|---|---|---|
| BIZ-1 | Route 3 for all users (Free / Basic): Paper, signals, scans, Copilot and "Trade in your broker app" on every signal surface; ATP's server sends no other user's LIVE order | DECISIONS 14 Nov; docs/design/ROUTE3_AUDIT.md | B1-B7 merged + flags decided + deployed + checked on production; phone + desktop screenshots; owner ✅ |
| BIZ-1b | "From your broker": his own broker's positions, holdings and today's orders as read-only lists on Positions / Money / Orders (flag `broker_book`, OFF) | INBOX + DECISIONS 14 Nov ("Ho") | merged + flag decided + deployed + checked on production at 1440 / 390; owner ✅ |
| BIZ-2 | Route 1 = Pro plan: a runner on the user's own machine; paid "we set up your VPS" service | DECISIONS 14 Nov; design on `claude/design-user-runner` | design ✅, then the same "done" as BIZ-1 |
| BIZ-3 | Route 2: exchange empanelment as an algo provider | DECISIONS 14 Nov | deferred - only after BIZ-1 / BIZ-2 are done |

### Phase 5 — Business launch (last; owner decisions)
| ID | Item |
|---|---|
| P5-1 | Chart reader port from Trade — only after the Trade reader passes the owner's answer key |
| P5-2 | Payments (Razorpay), plans, Journal as a paid plan |
| P5-3 | Self-signup / invite cohort ON; Google sign-in (owner's OAuth credentials; 10 Dec: company identity on the legal pages + footer, consent-screen steps in HOSTINGER_RUNBOOK, OPEN_QUESTIONS CO-Q1..Q5) |
| P5-4 | Mobile app (Play Console) + push |
| P5-5 | Marketplace + public API (the last phase, about six months out) |

## Status table (the session keeps this current; one line per item)
| ID | Status | Next action | PR |
|---|---|---|---|
| CH-EW | merged #1258; waits for deploy + owner check on the real site (Charts page, ui_v2) | 5 wave tools + degree / labels + Magnet; screenshot on the Charts page (not on small embedded charts); proof docs/design/chart-elliott-tools/COMPARE.html; EW-Q1..Q3 defaults | - |
| AMW-VISION | filed 5 Dec; V0 audit + build (atp-private PR 70); V6 proof pushed; owner 5 Dec: Opus model; round 1 accepted by the overseer; order 15 round 2 in progress, corrected by order 16: prompt v1.5 (owner OPT-FIT method, settings as inputs, IV / VIX / skew / events inputs), NIFTY read only + SENSEX trade by ratio, option-P&L track grading | V6 proof to trade-data vision_round1/; 7 Dec PRIORITY ORDER: VISION LIVE first (FULL / REVISE / CHECK, watcher events a-e, caps, owner-only Telegram; atp-private PR 73 + ATP PR 1253; questions VL-Q1..Q9); then deploy block, 3 sessions "VISION LIVE TEST", owner review; 9 Dec first live FULL read reviewed by the owner (content OK) -> fix 1 in progress (prompt v1.8 card / details, then v1.9 hedged net-credit structures only (OPT-FIT default set), then v2.1 zones / lines in the relevance range + automatic break re-reads (watcher z / l / b / d), then v2.2 FULL read at 08:00 with GIFT Nifty (addendum 4), chart layout, album + card with [Details], caps ON 1/3/4, CHECK events; atp-private PR 77 + ATP PR; VL-Q10..Q20); 11 Dec order: prompt v2.9 - (A) classic S/R, trend lines, channels drawn + watched, (B) independent REVIEW / FIX before Telegram, auto entry waits for the review - in progress | - |
| AMW-BOT | G0 round 3 merged (owner "Merge 69", atp-private #69; host by ATP_PRIVATE_REF); round 3 NOT approved (7 Dec); round 4 NOT approved, its fixes 1-5 kept (trend from the larger structure, unresolved largest named + working degree, every leg labelled, no label under chart controls, area without tolerance; draft atp-private #72 / #1252); round 5 NOT approved, its fixes 1, 3, 4 kept (trade-side panel invalidation, Q1-side Next, phone degree-1 tier); round 6 in progress: every rule on the new-move count (R-D3), the new move drawn, Q1 check from the new move (corrective -> AMBIGUOUS), one Invalid / Decides line, phone text off candles, Q105-Q108 accepted; proof on a blind seeded random NIFTY holdout of 8 cut points + vision v1.5 side by side + outcome after the as-of (review_round6), WAIT APPROVED; holdout = 2022-01 -> 2024-12 only, every other period open (7 Dec; Trade + atp-private branch claude/holdout-2022-2024); the next G0 holdout set is drawn from 2022-2024. G0 round 2b (6 Dec): layout APPROVED, count NOT approved - coded engine in shadow (stored, not sent); A1 bridge + B1 loader + contract v2 (#1211) merged; A3 drawables merged (atp-private #57); B2a + B2b merged (#1212): AMW A1 as a second engine on the runner (flags `amw_a1_bot` ON owner org / `amw_a1_bot_users` OFF), signals in the feed, PAPER entries through the pipeline and every gate; B3/B4 chart layer merged (#1213); B6 bot page built (draft PR #1214, claude/amw-bot-page): /deployments/amw-a1 behind `ui_v2` - status, his bot settings (instrument / lots / option fields, server-validated, LIVE refused under the PAPER lock; closes AMW-BOT-Q11), recent signals with the bot's outcome, its PAPER trades; no migration | green CI + merge of #1213 and the B6 PR; deploy; owner sets the bot's instrument on the page; owner ✅ on the live chart and the page | claude/amw-chart-layer; claude/amw-bot-page |
| AMW-DIAG | merged (atp-private), deployed with engine 3bdd165 (16 Dec) | owner check on the real site | claude/amw-engine-diagonal-fix (atp-private) |
| AMW-FALLBACK | filed 15 Dec; engine read path merged (#1337, deployed); charts cleaned in #1340 (owner ✅ 15 Dec), merging on green; deploy after 15:30 IST | deploy + real-site check | claude/amw-fallback-charts |
| AMW-PARITY | merged (atp-private), deployed with engine 3bdd165 (16 Dec) | owner check on the real site | claude/amw-engine-prompt-parity (atp-private) |
| AMW-SELFREVIEW | merged (atp-private + ATP review line), deployed (16 Dec); REV-DRAW follow-up below | owner check on the real site | - |
| REV-DRAW | owner 16 Dec "REV-Q1 ani REV-Q2 doni default ok, kara"; engine merged atp-private #97 (count drawings from the reviewed read, text-only fix = "Review: PASS (note reworded)"); ATP #1349 merged; proof trade-data handover/atp/rev_draw_proof | deploy with the new ATP_PRIVATE_REF + owner check | claude/rev-draw (both repos) |
| ZONE-LTP | owner 16 Dec; merged #1347: no demand area above the last price / supply below, nearest zone each side (vision layer, AMW plan, Conclusion, engine charts) | deploy (main 39abd379e), owner check | claude/zone-ltp |
| CHART-FS | owner 16 Dec; merged #1348: screenshot + drawing tools in full screen, "More drawing tools" name, missing chart data reloads by itself | deploy (main 39abd379e), owner check | claude/chart-fs |
| CANDLE-HOLE | owner 16 Dec (buyer area shown above the price on stale bars); merged #1350: the server store fetches missing stretches between stored rows | deploy (main 39abd379e), owner check | claude/candle-holes |
| AMW-MAP | owner 16 Dec: MAP-Q1..Q3 defaults approved + support / resistance and trend lines; engine merged (atp-private #98, 8af81a5, plugin 0.29.0); ATP merged (#1351, 80894072); deployed 17 Dec (808940725304, engine 8af81a5, health OK, no migration); owner check on the site pending; MAP-Q9..Q11 approved 17 Dec -> AMW-TG | engine + ATP PRs, before / after proof, owner check | claude/amw-map (both repos) |
| AMW-TG | owner 17 Dec "MAP-Q9, Q10, Q11 teenhi default ok, kara"; building (ATP): Telegram engine read - one trend line + each timeframe's own structure, no label off its candle, AMW-MAP layers on the Telegram chart | ATP PR, before / after Telegram charts, owner check | claude/amw-tg-chart |
| AMW-CHECK | owner 17 Dec "Engine chi cheklist de, tyanusarach tyane kam karave"; checklist C1-C28 with status vs code written (trade-data handover/atp/amw_check, private): 22 done, 2 partial, 3 missing, 1 to verify; CHK-Q1..Q3 approved 17 Dec, building (engine + ATP checklist display) | engine PR + ATP PR, proof, owner check | claude/amw-check (both repos) |
| AMW-LIVE | owner 17 Dec (Terminal shows only B, C, D?; no S/R, trend lines, area): engine on real bars delivers S/R + trend lines + trade map through the ATP contract (provider run); live chart cause open -> engine-proof dump (in the AMW-CHECK ATP PR); area found 2 / 20 reads (1-9 points wide), READY 0 / 20 -> AREA-Q1 | owner decision AREA-Q1, live dump | - |
| OPT-FIT | P0 plan merged (#1235); order 16 (6 Dec): input = the vision decision (not the coded provider), vision-vs-option_fit cross-check, lots / risk checks / exits only from the owner's settings, Telegram + app push approval; P1-P4 built continuously | P1 merged (#1245); P2 (Conclusion section "Option structures" behind `option_fit`, OFF, owner org; Options Builder hand-off) PR #1246; P3a (bot instrument "Option structure" -> proposal on the fit's exact legs, Approve -> PAPER; fix: an approved AMW A1 bot proposal was never placed; SENSEX in the bot symbols) and P3b (the structure card: facts, numbers per lot, vision cross-check, legs; Approve / Reject / Snooze / Details on Telegram, app push as every proposal) in draft PR #1247 (claude/optfit-p3); P4 (bot switch "Exit at the reading's levels", `chart_exit`, default off: an approved structure also closes at the vision reading's invalidation / first projection; OF-Q16) in draft PR on claude/optfit-p4; P3c (sold strikes on the 15M photo) waits for the vision proof's APPROVED (the album lives on the atp-private vision branch); owner APPROVED before PAPER on and before LIVE | claude/optfit-p3 |
| UI-H | superseded 6 Nov (RT6-1: Wave 0 merged #510, the page waves done in UX-2 / UI-28; W0-4 moves to UI-H-BUG) | Wave 0 fixes ✅ (25 Oct), #510 merging; page waves carry H9 (phone titles never truncated, e.g. "Sectors & ind…") and W0-4 (ISO dates -> "27 Oct 2026"); then Wave 1 | #503, #510 |
| UI-H-BUG | merged #505-#509; waits for deploy + owner check of C1 / B1 (audit 6 Nov) | bug lane: C1 (merged #506: history ends at the last session close, empty state with its reason, `atp.sh probe-candles`), B2a/B2b (merged #507: "as of" the last session close, "Spot: last close", `atp.sh probe-chain`), B3+B4+Orders time (merged #508), A1 (merged #505), B1 (#509: own-broker chain reads = the user's session snapshots; Analyses / Charts / OI reads no longer refused) - small PRs, each with proof | C1: #506; B2: #507; B3/B4: #508; A1: #505; B1: #509 |
| UI-H-CA | superseded by UI-28 (CA6-1 hues -> U4 one accent, owner ✅ 30 Oct) | CA1-CA8 ✅ (25 Oct); fix CA6-1 distinct bottom-nav hues (Today blue, Charts violet, Signals amber, My trades pink, More teal; AA + colour-blind check), Option chain spot = chart feed check; then merge #534 | #534 |
| UI-H-DM | merged #536; waits for deploy + owner ✅ on the dark phone page (audit 6 Nov) | dark-mode contrast DM1-DM5 in colour_v2 dark tokens (surfaces, borders >= 3:1, icons/labels >= 4.5:1, primary + active >= 7:1, Appearance "High contrast", ratio test); stacked on #534; phone comparison page (dark, normal + high contrast) | - |
| UX-2 | merged (last PR 8 #907; OC-5 answered by B2b); waits for deploy + owner check (audit 6 Nov) | Session B, plan docs/design/UX2_PLAN.md: merged H9 #559, UX-6 #560, UX-2 search #563, UX-5 #564, UX-7, UX-4, TD-1 #577, OC-1/2 #579, Orders #581, Charts H7 #582, UX-9 ticket #583; UX-8 density #578, OC-4 #593 merged; next OC-5; PR 8 (Terminal watchlist) waits on Session A T2/T3; owner deploys + checks | #577-#583 |
| UX-11 | folded into UI-28 (U2 numbers first; owner ✅ 30 Oct) | Session B: "Numbers first" (ATP_ORDER_UX11.md): merged #584 #585 #586 #587 #589 (incl. #588); #594 (Option chain, Signals, Paper bot, Risk, Ideas, Setup, AI keys, Help + guard on 25 pages) on CI; then owner deploy + check | #584-#594 |
| UX-11b | folded into UI-28 (U2; owner ✅ 30 Oct) | Session B: "Numbers first, logical colour" whole-app pass (ATP_ORDER_UX11B.md): C1 + C6 #622, C2 Today #623, C3 dishes #624, C4 + C5 #625, C7 + C8 #626 all merged 28 Oct (no migration, no new flag); next: deploy, owner checks on the site | - |
| UX-12 | done | Session B: purple dot-grid backdrop behind the v2 page header band, Appearance toggle, default on; merged #609, deployed 77a50057db57, owner OK 28 Oct | #609 |
| UX-13 | done | Session B: bottom-bar option C (colour on the icon, round fill only on the tab on screen), lighter tile grid lines; merged #609, deployed 77a50057db57, owner OK 28 Oct | #609 |
| UX-14 | folded into UI-28 (U4 palette = colour_v3; owner ✅ 30 Oct) | Session B: "Professional palette" (ATP_ORDER_UX14.md): colour_v3 token set behind its flag, CI contrast for every pair, ONE comparison page (Today, Terminal, Screener, My trades, Signals; 390 + desktop, dark + light); owner 28 Oct: ON by default ("Keep Default on always"), the flag kept to turn it off (Admin -> Features) | - |
| UX-15 | merged - deploy + owner check | Session B: Positions tab to the broker standard (owner 28 Oct), #639: standard columns and definitions, total P&L first, one amber chip for a missing price / stop, no theory text on screen; Terminal + My trades | - |
| UI-H-TF | merged #540 (TF-1); waits for deploy + phone check (audit 6 Nov) | TF-1 one timeframe control everywhere (grouped dropdown + custom interval + starred favourites; phone dropdown + 3 favourites); shared component replaces TimeframeTabs | - |
| SB-1 | in review (the button, icon rail and per-user memory were built in M57 U7-1; SB-1 adds the 44 px touch target on a tablet) | desktop sidebar show / hide button (collapsed = icon rail), remembered per user; after the limit resets | #910 |
| PRE-1 | in review | pre-open Daily / 1H / 15M charts from ATP's own job (owner "Default yes" 4 Nov): Trade's pre-open chart code in atp-private + gap band, official close, phase in the title; flag `preopen_charts` OFF, owner turns it on | atp-private #15, #914 |
| AN-1 | merged; waits for deploy + owner ✅ | Analyze a chart from a symbol picked by search (ATP draws its own chart; AI only and Advanced both stay); "Analyze this chart" in Ask AI on Charts and the Terminal (owner "Default yes" 5 Nov) | #916 merged |
| ADV-3 | merged; waits for deploy + owner ✅ | Advanced analysis = code + AI (owner 5 Nov): atp-private #17 hybrid entry point (the AI study on ATP's reading, only the reading's prices) + the full AI study block in the result; Terminal "Analyze this chart" carries its timeframe | atp-private #17, #917 |
| CH-1 | merged #919; waits for deploy + owner ✅ | The Copilot chat on every page (round button, same chat, page symbol, ready questions); analyst register by default; answers in the question's language (owner "Default yes" 5 Nov) | (this PR) |
| CH-2 | merged #919 (migration f2c4a6e8b012); waits for deploy + owner ✅ | Claude-like Copilot chat sessions: New chat, the list of his conversations, open / rename / delete; migration f2c4a6e8b012 (owner "Ho finish all job" 5 Nov) | (this PR) |
| CH-3 | merged #921; waits for deploy + owner ✅ | Start a strategy from the chat: a complete draft tested on past data offers "Start this strategy" (mode-neutral) -> the Trading bot panel (tested line, "Save and go to Start") -> his own Start on paper; PAPER only from the chat (owner "Default yes" 5 Nov) | (next PR) |
| DATA-H | merged (#515, #747, #811 + fixes); owner runs `atp.sh lake-backfill` (health 6 Nov: 8 MISSING / SHORT) + health; closes the BR-0 gate (audit 6 Nov) | market-lake history backfill + daily append + auction-close rule + health + honest "history loading" (DH1-DH6) | - |
| CP-V | superseded 6 Nov (RT6-2: M59 CR-4 chart attach + M72 PR-5 Advanced analysis cover it; no new build) | review done twice (CP_V_REVIEW.md 24 Oct, CP_V_SPEC.md 26 Oct); fixed spec ✅ 26 Oct (CPV-15..17 defaults); build after DATA-H | #555 |
| P1-1 | done (✅ 24 Oct) | owner deploys; check on production | #447 |
| P1-2 | in review | notice (TT12-1) added; owner: "Merge" after green CI, then deploy (no migration) | #494 |
| P1-2b | in review | org min R:R OFF (0 = not set; an old stored 1.2 = not set), parity tests live / paper / both backtests; owner: "Merge" after green CI, then deploy (no migration) | #497 |
| P1-3 | waiting for owner | deploy, universe sync ON, "Enable trader features"; then day-one test on production | #470 |
| P1-4 | in progress | audit #906; 2.5 view memory (6 Nov, #922); 2.3 embedded charts: tap to activate + first-time hint + touch e2e (6 Nov); next: phone recording | row 18 |
| P1-5 | waiting for owner | `data_hub` ON via "Enable trader features" after the deploy; API-call numbers before / after | - |
| P1-6 | in progress | TF-1 one timeframe control #540 merged 26 Oct. T1 + fixes ✅ (25 Oct): #510 + #493 merged; `terminal` ON by default merged (#533, T-D1), live after the deploy; the two unbuilt panels hidden (#539). Owner TL-1..TL-4 (25 Oct: chart panel never navigates; 45/35/20 layout + gutters; compact chain + column picker; compact order panel) with T2. T2 target 29 Oct: TT-1 LIVE sender (own PR; LIVE switch stays the owner's), TT-9 partial exit + reverse, TT-10 modify / cancel (PAPER). T3 target 2 Nov | #493 |
| P1-6c | in review | PR 1-3 merged (#524, #527, #529, #553); CX2 trailing (LOCK / TRAIL) merged via #603 27 Oct with the owner review F2-F7 (stop in force = engine state, signed P&L, shared option cards, one-line dialogs); owner ✅ on shots with fixes; waits for deploy + owner check | #601, #603 |
| P1-6d | in review | SX: Exits for this strategy on the basket ticket, LOCK_TRAIL / BREAK_EVEN, one combined exit (origin SX) at the fill; merged #603 27 Oct (SXQ-1..4 in OPEN_QUESTIONS); waits for deploy + owner check | #603 |
| BSK-STRIKE / SX-MULTI | merged (#1344, #1345), deployed 16 Dec (6f68b16); owner check on the site | Owner 16 Dec: strike control on every basket leg; strategy exits on all three measures together, first to fire exits all legs (one combined exit per measure) | INBOX 2026-12-16 |
| CON-AMW | merged (#1346), deployed 16 Dec (6f68b16); owner check on the site | Owner 16 Dec: AMW A1 read as a Terminal Conclusion source; its plan areas highlighted on the Conclusion chart; after BSK-STRIKE / SX-MULTI | INBOX 2026-12-16 |
| P1-8 | merged #554 (phone-bar entry built); owner: Enable trader features + `atp.sh lists-sync`, then ✅ screenshots (audit 6 Nov) | 26 Oct: W-PR #554 merged (owner ✅): Watchlist page + phone bar tab after Charts, behind `ui_v2` + `watchlists`. On main: server lists + Charts watchlist panel (chooser, search, sort, copy to my list, live ticks with `data_hub`). Missing: `watchlists` flag OFF in production; lists empty until the universe sync runs (P1-3); no Watchlist entry of its own on the phone bar (only inside Charts). Plan: (1) owner turns on via "Enable trader features" + System tab refresh; (2) W-PR: Watchlist page / phone bar entry using the same panel, behind ui_v2; (3) screenshots for ✅ | - |
| P1-B1 | in review | merged #575 + #595; deployed 27 Oct 21:00 IST (a5db3e1), instrument master ok (91,037 rows, no error); owner check 28 Oct 09:15: a PAPER ticket on a NIFTY contract | #575, #595 |
| SCR-FIX | in review | A-E merged 28 Oct (#614, #619, #618, #613, #620); PROOF page docs/design/SCR_FIX_PROOF.html (6 Nov); waits for owner ✅ | - |
| DEF-0 | merged - deploy + owner ✅ | PR 1-4 + fix #641 merged; deploy line ece32fd8 / e2f099f2 sent (migration yes: d4 d5 d6); owner ✅ on PROOF | - |
| UI-STD | superseded by UI-28 | Session B: owner order 28 Oct filed; docs/design/UI_STANDARDS_AUDIT.md written; first report (confirmed / not reproduced) next, then PR 1 = A1-A8 | - |
| UI-STD-C | superseded by UI-28 (U7) | - | - |
| UI-28 | owner ✅ 30 Oct; awaiting deploy + real-site check | Session B: U1 #640, U2 + U1.10 / U1.11 #647, U3 #650 #653 #675 #676 #679, U4 palette #681 + Today numbers first #683, U5 #686, U6 OI view #689, U7.1 #690, U7.3 #698, U7.4 #692, U7.5 #694, U7.7 #697 merged (U7.2 already covered by StrategyExitsV2, U7.6 earlier); SEBI text parked (UI28Q-1 on hold); UI28Q-2 decided: organisation-wide (owner "Default yes"); final before / after page ✅ 30 Oct; polish #709 (strike chips one row) | owner ✅ on the before / after page |
| ADM-1 | in review | #711 | owner ✅ on the before / after page |
| AP-FIX | merged - deploy + owner ✅ | text lost (DECISIONS 29 Oct): AP1 = AUD-V1 #643, AP4 / AP7 in DEF-0 | - |
| CP-FIX | waiting for owner | text lost and no item quoted anywhere; out of the BR-0 gate until restated (DECISIONS 29 Oct) | - |
| OI-V2 | merged - deploy + owner ✅ | text lost (DECISIONS 29 Oct): the regime flip = AUD-V5 #648 | - |
| PX-1 | merged - deploy + owner ✅ | text lost (DECISIONS 29 Oct): P1 = AUD-V2 #644 | - |
| AUD-V1..V7 | merged - deploy + owner ✅ | V1 #643, V2 #644, V3 #645, V4 #646, V5 #648, V6 #649, V7 #651 merged 28 Oct; in e2f099f2 (deploy line sent); v1.0.0 tag + branch prune need the owner (proxy 403) | - |
| AUD-G1.1..G1.7 | in progress | G1.1 #654, G1.3 #652, G1.4 part 1 #655, G1.5 #670, G1.6 part 1 #656, G1.7 #657 #671 merged; G1.2 waits for the owner's company / grievance details; G1.4 part 2 waits for a Sentry DSN; G1.6 part 2 #708 (ruff ASYNC + I, UP + ESLint ratchets, mypy +3) on CI | #708 |
| AUD-T1..T3 | merged - deploy + owner ✅ | T3 #673 (flag `why_no_trade`, migration d0f0a1b2c3d7), T1 #687 (`my_day_card`), T2 #685 (`expiry_checklist`; owner to read the 4 broker notes); all flags OFF | - |
| AUD-G2.1..G2.5 | merged - deploy + owner ✅ (WhatsApp waits) | G2.1 #693, G2.3 #700, G2.4 #696 (migration d0f0a1b2g204), G2.5 webhooks #701 (`alert_webhooks`) merged; G2.2 live push #702 (`live_push`) merged; WhatsApp waits for the owner's number | - |
| AUD-T4..T9 | in progress | T4 #695 (`paper_report_card`), T6 #703 (`setup_recall`), T7 #688 (`cost_meter`), T8 #691 (`status_page`, migration d0f0a1b2c3d8), T5 #707 (`read_chart`; full reader lifecycle waits for P5-1) merged; T9 pricing waits for the owner | - |
| P1-7 | waiting for owner | `smart_execution` ON ("Enable trader features"); check the basket confirm on production | #468, #474 |
| FN0 | merged #538 + #542 (docs); waits for owner ✅ on the table (audit 6 Nov) | functional audit (no code), merged with P2-1: feature + flag table with status, evidence and fix item | - |
| FN1 | in review | definition of done D1-D7 in docs/WORKING_RULES.md §4; per-feature list docs/FN1_CHECKLIST.md (every flag in one row, test_fn1_checklist.py) + the owner's read-only production check block; nothing ticked until FN7 | - |
| FN2-FN7 | in progress | FN2 gap audit docs/design/FN2_GAP_AUDIT.md (6 Nov: 7 built behind flags, 7 partial, PR list a-k); FN2-c math functions built (6 Nov); FN6 note docs/design/FN6_SEBI_ALGO_NOTE.md delivered (G1 hosting model is an owner + lawyer decision before LIVE); 14 Nov: Option A dropped for other users, Route 1 user-runner design docs/design/USER_RUNNER.md for review); 14 Nov: Route 1 approved (RUN-Q2 pilot VPS PAPER + LIVE on his account, RUN-Q3 Angel One, RUN-Q4 PAPER on ATP), S1 module boundary test + local SQLite pipeline spike (claude/runner-s1-boundary); S6 signed runner image + one-line installer (claude/runner-s6-image, stacked on S2); FN2-f weekly / monthly alert rules, FN2-g save matches as a watchlist, FN2-i past runs (6 Nov); FN2-b bars-ago control, FN2-d reference filters, phone 44 px fixes (6 Nov); FN2-a 15 more indicators: CCI, MFI, Williams %R, OBV, Aroon up / down, Keltner (3), StochRSI, TMA, Ichimoku (4, causal spans) (6 Nov); FN2-j "Look back" (who matched on a date, how matches moved, backtest) and FN2-k Rankings panels on the existing APIs, in More tools (6 Nov); FN2-h a screen alert rule on a whole screener list (universe_key, batched like the screener; migration a7d3e9b1c4f6) (6 Nov); FN2-e PCR / ChainBias / MaxPainDistancePct / FuturesOI on the run, the Copilot run and bar-close alerts from stored chain snapshots, same-session only (7 Nov) |
| P2-1 | merged (apply step #598 + #855); waits for deploy + owner ✅ (audit 6 Nov) | table sent (docs/design/P2_1_FLAG_AUDIT.md: 26 unfinished flags, finish 10 / keep OFF 15 / remove 1); owner ✅ 26 Oct (FA-1..3 defaults); next: apply in the catalog / admin list (build PR) | #556 |
| P2-2 | not started | Copilot jobs 1-8 + own key + tools end to end (parts built, flags) | - |
| P2-3 | in progress | audit 7 Nov: browse / adopt / Paper bot / signals already built (template ids, PAPER only); 7 Nov: Strategies › Library shows the templates with the sentence a signal says (from the template's own tokens, guard-checked) + "Use on the trading bot" / "Test it first"; waves excluded (DECISIONS 6 Nov); next: J3 proof run | - |
| P2-4 | not started | daily rhythm ON (built, flag) | - |
| P2-5 | not started | Analyze a chart ON (beta) | - |
| P2-6 | not started | help centre + page tours complete | - |
| P2-7 | not started | positions for options sellers + Performance page | - |
| P2-8 | merged (#1147, #1148, #1150; owner "Default yes and go ahead" 21 Nov); waits for deploy after 15:30 IST (3 additive migrations) + `discipline_engine` ON + owner check on the real site ✅ | J1 broker sync, stored chart picture, spread as one entry, plan vs actual; J2 private check-in; J3 day / week / month reviews (first-20 rule); J4 My proof; J5 if-then plans + process goals; J6 Telegram / e-mail (OFF by default), tabs, tour; JV2-Q1..Q10 decided | #1147, #1148, #1150 |
| M45 | merged (MA-3..MA-6 #580, MB-7 #600); owner decides the `multi_account` flag; LIVE fan-out only on his words (audit 6 Nov) | MA-1a #568, MA-1b #569, MA-2 #571 merged; MA-3/4/5 PAPER fan-out, one exit, checks + alerts + retry (migration f1b3d5e7a9c2) #576; MA-6 ticket "Run on" + practice accounts page in review; then flag decision + deploy (owner's one command); LIVE fan-out only on the owner's LIVE words | MA-6 PR |
| P3-1 | waiting for owner | the R2 bucket + key escrow, then the restore drill | - |
| P3-2 | not started (parallel) | monitoring + alerts (parts built, row 17) | - |
| P3-3 | in review | rollback test of `atp.sh`: audit done (real-container rehearsal already green on main in staging-stack.yml `rollback`); added hermetic A->B->C rollback / `--to` / failed-health tests (per PR) + the one-command rollback in HOSTINGER_RUNBOOK section 9; owner decision P3-3-Q1 (failed-health rollback leaves the API on the older image) | - |
| P3-4 | in progress | checklist docs/design/P3_4_SECURITY_DPDP_CHECKLIST.md (6 Nov: 49 rows - 18 done, 23 partial, 6 missing; DPDP Rule 4 from ~13/14 Nov 2026, most duties ~May 2027); next: breach runbook + erasure gaps; erasure gaps B9 fixed + breach runbook (DPDP Rule 7, CERT-In 6 h) (6 Nov); user prefs erased + privacy notice B15 (6 Nov); 7 Nov: D25 processor register docs/legal/PROCESSORS.md (contracts: owner / lawyer), D8 export lists the processors, D11 nominee (Settings › Account › Your data; migration b3d5f7a9c1e4); next: lawyer items, Eighth-Schedule language |
| P3-5 | waiting for owner | the lawyer's text | - |
| TP-1 | not started | starts only after Phase 1 is complete | - |
| BR-0 | waiting | gate only: SCR-FIX (in progress), AP-FIX, CP-FIX, DATA-H backfill, P5-1; BR filed 28 Oct, plan only | - |
| BR-1 | not started | after BR-0 + the owner's ✅ on the BR review | - |
| BR-2 | not started | after BR-1 | - |
| BR-3 | not started | after BR-2 | - |
| TP-2 | not started | after TP-1 (in order) | - |
| TP-3 | not started | after TP-2 (in order) | - |
| TP-4 | not started | after TP-3 (in order) | - |
| TP-5 | not started | after TP-4 (in order) | - |
| TP-6 | not started | after TP-5 (in order) | - |
| TP-7 | not started | after TP-6 (in order) | - |
| TP-8 | not started | after TP-7 (in order) | - |
| TERM-2 | in progress | step 1 (context bar) next; TERM2.md first | owner ✅ per step |
| CP-UX | not started | after TERM-2; CU1 first | - |
| SB-UX | not started | after CP-UX CU1; SU4 second | - |
| CT-1 | not started | Terminal parts in TERM-2; Charts-page parts after CP-UX / SB-UX | - |
| REV-1 | in progress (approved 30 Oct) | M1 H1-H5 + S1-S3, S5 + B1-B5 in parallel; then M2, M3 | claude/rev1-* |
| M55 | in progress (approved 30 Oct) | Phase A table, then S1-S8 in parallel, T1-T3, rest | claude/m55-* |
| M57 | in review (built with M60, one PR; flag ui_v2) | U7 sidebar show / hide | claude/m57-m60-sidebar |
| M58 | built (layoutModel T4, #1046; audit 21 Nov); waits for ✅ | T4 Terminal gutters + Panels steppers | claude/m58-* |
| M59 | built: CR-1 card, CR-2 attach, CR-4 hybrid (flag chart_analyze_hybrid; audit 21 Nov); waits for flag + ✅ | Copilot reading card + Analyze a chart reachable / hybrid (CR-1..CR-6) | claude/m59-* |
| M60 | in review (built with M57, one PR; /watchlist, /charts, /screener/custom kept until their new homes exist) | Sidebar / tabs rationalisation: before/after table + mockups | claude/m57-m60-sidebar |
| M61 | built: OI-1, PCR-1..3, OI tab (audit 21 Nov); waits for ✅ | Option chain OI / PCR tab fixes (OI-1..OI-6, PCR-1..PCR-4) | claude/m61-* |
| M62 | built: journal JN-1..JN-5 (flag discipline_engine; audit 21 Nov); waits for flag + ✅ | Trading journal: entry editor, attachments, manual trade, stats, weekly review, export (JN-1..JN-5) | claude/m62-* |
| M63 | Phase 0 started (owner order 30 Oct) | Feature inventory: production truth table, public inventory + CI guard, trader pack for the owner, hide / build stubs, duplicates, quality floor (I-1..I-7, L1-L11) | claude/m63-* |
| M64 | built: risk limits RM-1..RM-6 (audit 21 Nov); waits for ✅ | Order-time risk checks: one Risk limits page, stated defaults, never-silent blocks, spreads as one structure (RM-1..RM-6) | claude/m64-* |
| M66 | in progress (EN-1 #801, EN-2 #804, EN-3a #806 merged; M71 W2-C #816 merged; engine waits for the M65 snapshot + atp-private tag; flag trade_engine OFF) | Engine takeover: Trade's signal engine inside ATP via a generic provider boundary + private package; data adapter, runner into existing paths, parity CI + shadow run, UI behind flag `trade_engine` (EN-1..EN-7) | claude/m66-* |
| M68 | merged: PR-0..PR-9 (PR-9 TS-6 notice + TS-7 literals guard in #902); waits for deploy + owner ✅ | Universal trade settings: no hard-coded / pre-chosen trading default; one Settings › Trade settings area, every field "Not set"; ask in the ticket; templates / packs / Copilot / engine only suggest; pro facilities as settings; migration keeps only saved values; CI guard on trading literals (TS-1..TS-8) | claude/m68-* |
| M71 | built, deploy pending; PL-7 (seed from trade-data) in progress (merged 31 Oct-1 Nov: PL-1b feed #813, PL-1c backfill #811, PL-2 limits #814, PL-3 read service #812, PL-5 terms #810, wave 2 #815 #816 #817 #818 #819 #820 #822, fixes #823 #824; no migration; flags market_store_reads / MARKET_FEED_ENABLED / MARKET_BACKFILL_ENABLED OFF; PL-6 proof (calls/day before-after, NIFTY 50 1H scan) after the owner turns reads on) | Permanent fix for broker API limits: own market-data store as the single source, broker WebSocket feed + 1m bars, paced backfill + gaps only, published-limit budgets in all windows per credential (data / orders pools, exit reserve), store-first reads, feed health, data-terms decision (PL-1..PL-6) | claude/m71-* |
| M72 | in progress (owner order 1 Nov): review docs/design/M72_REVIEW.md; CP-0 eval #829 and PR-1a safety #834 merged; PR-1b platform key + caps accepted; PR-1c planner in the chat built (flag `copilot_agent` OFF) + the owner-run live eval (`atp.sh ai-eval`, M72Q-7); PR-2 answer format, PR-3 context, PR-4 options toolkit + F12, PR-5 chart reading (engine read in public words only, M72Q-3 default), PR-6 plain English -> editable screen / alert drafts, PR-7 Copilot watch (opt-in cards with his own numbers, flag `copilot_watch` OFF), PR-8 coach (his own journal week as numbers + his own questions back, `discipline_engine`), PR-9 ticket PREPARATION from his own words (flag `copilot_ticket` OFF), PR-10 Marathi / Hindi answers + voice input (flag `copilot_languages` OFF), PR-11 Copilot memory saved by the user (flag `copilot_memory` OFF) built on local branches (not pushed) | AI Copilot rebuild: LLM agent over ATP read tools, numbers-first cards, context everywhere, options-seller toolkit, chart reading, plain English to tools, proactive watch, coach, ticket PREFILL only, languages + voice, memory | ATP_ORDER_M72.md |
| M73 | built: social login (audit 21 Nov); waits for the provider keys (owner) + ✅ | Sign-in page: provider-generic social login (Google + Facebook), safe account linking, same sign-up rules, security + audit, sign-in page review, owner setup block | ATP_ORDER_M73.md |
| M74 | not started (owner order 1 Nov; after the M73 provider layer) | "Continue with your broker" sign-in: configured platform-app brokers only, one login = app + that day's broker session, safe linking, capability table, owner apply block | ATP_ORDER_M74.md |
| M75 | merged: NAV-4..8, W-1..W-4, W-6..W-10 (W-9 / W-10 via #902; flags trigger_plans, broker_gtt OFF); W-11 proof open; waits for deploy + owner ✅ | Copilot trading workspace: in-place chart + auto AI analysis + code-drawn engine annotations + PNG/PDF, trade plan panel, user-placed orders, trigger plans (broker GTT / ATP trigger engine); app-wide no-navigation rule | ATP_ORDER_M75.md |
| M76 | merged: MP-0..MP-14 (MP-7..MP-14 via #902, flag copilot_workspace OFF); M76-1..4, MP-12 dry-run, MP-15 proof page merged via #903; waits for deploy + owner ✅ | Copilot workspace facilities: pre-trade check card (facts only, per-warning switches, never blocks Place), what-if / scenarios, execution helpers, position cards, watch cards, trigger-plan dry run, session summary, similar past setups, teach-on-chart | ATP_ORDER_M76.md |
| M77 | merged: SX-1..SX-7 (SX-6 sections 7-10 via #902); open: SX-8 proof page (+ the owner saves one real PDF) | Save study: PDF (12 sections) / PNG / CSV / JSON, My studies, bulk export, print-safe A4, information-only footer | ATP_ORDER_M77.md |
| M78 | merged #850 (1 Nov); waits for deploy + owner ✅ | Band label legibility: chips over candles, AA contrast, same label format, padding, prices on tap / hover | ATP_ORDER_M78.md |
| M79 | in progress (owner order 1 Nov; supersedes the v1 parts of M66: step 1 = review + merge atp-private PR #1, then review + merge import/engine-snapshot-v2; flag trade_engine OFF) | Engine takeover on engine-snapshot-v2 (Trade 813358b): T1-T14 plan with C1-C6 corrections, byte-equal parity per layer | ATP_ORDER_M79.md |
| M80 | in progress (owner order 1 Nov; one PR) | Admin feature flags: re-audit all flags, exact status states with the setup item, live ✓ / ✗, not-built switches disabled, no ON/OFF change | ATP_ORDER_M80.md |
| PAPER-NR | in progress (owner 1 Nov; one order-path PR after M68 PR-5) | PAPER entries are never refused for margin, capital or the user's own risk limits (shown as information); LIVE unchanged; exits never blocked; kill switch / Phase-0 lock stay | DECISIONS 1 Nov |
| M82 | merged #858 (+ #860 baselines, #861 test isolation) 1 Nov; waits for deploy + owner ✅ | Copilot "Today's read": last session's read with date, exact reason, in-place Read now | ATP_ORDER_M82.md |
| M83 | merged with M82 in #858 (1 Nov); waits for deploy + owner ✅ | Market pulse: ONE Read now refreshes every card; each card shows its own time or failure reason | ATP_ORDER_M83.md |
| M84 | in progress (owner 2 Nov) | Analyze a chart: Advanced analysis detects symbol and timeframe from the uploaded chart; fields optional | DECISIONS 2 Nov |
| M86 | in progress (3 Nov) | book-knowledge chart reader (trade-data M85) in Copilot: W1 service (private reader in atp-private), W2 second chart, W3 cards, W4 cost; proof on 3 real charts | ATP_ORDER_M86.md |
| M85-J | merged #935 (8 Nov); waits for deploy + owner ✅ | Journal in More › All pages (phone): tile with icon, opens /positions/results/journal in place, page search finds "journal"; behind discipline_engine like the page | INBOX / DECISIONS 8 Nov |
| M86-NB | in progress (owner 8 Nov) | No shared live / intraday feed between users (D4 guard, D5 owner unchanged); no-broker cards show the last EOD close "Last close <date>" + one in-place "Connect your broker for live prices" (D1 audit, D2, D3); proof phone 390 + desktop dark | INBOX / DECISIONS 8 Nov |
| M88 | in progress (owner 8 Nov) | Journal imports outside trades from a CSV / Excel file (Zerodha, Upstox, Angel One, Dhan, Groww, Fyers, own sheet): preview + column mapping, FIFO pairing, duplicates skipped; Stats / week / weekly review read them; each trade "Show on chart" in place (Daily EOD) + Save image | INBOX / DECISIONS 8 Nov |
| M85 | merged #901 (+ DATA-FIX D1 live price on the chart card); waits for deploy + owner ✅ | Upstox: Analytics Token asked once; no daily "login ended" while it works; daily login only for orders | ATP_ORDER_M85.md |
| BRK-1 | merged #902 (A gates removed, B automatic logins, C guides; docs/brokers/EASIEST_LOGIN.md); waits for deploy + owner ✅; open questions BRK1Q-1..4 | Easy login + visible step-by-step guide for every broker: gates removed, easiest official login, numbered guide in each connect panel | ATP_ORDER_BRK1.md |
| STRAT-X | not started (owner 30 Oct: "build what you think is right") | Built-in min R:R OFF, stop / target labelled suggested; 4 new templates (PDHL, 52WH, RS vs NIFTY, weekly + daily pullback) | claude/stratx-* |
| SCR-AUDIT | waiting for owner (9 Nov) | report done: 48 screens on real data (17 OK, 13 problem, 9 bug, 5 data limit, 4 not run); private report + charts in trade-data review/atp_scanner_audit_2026-11-09; fixes wait for M93-Q1..Q3 | DECISIONS 9 Nov (M93) |
| M94 | merged (#972-#982); deploy 4a6ff0e2 given, waits for deploy + flag decision + owner ✅ | intraday_pack OFF; proof ZIP sent 10 Nov | DECISIONS 10 Nov (M94) |
| M95 | merged (#983-#990); waits for deploy (migration a3c5e7f9b1d4) + guest-demo build on the server + flag decisions (guest_demo, marketing_site) + the owner's real WhatsApp preview screenshot + ✅ | proof ZIP sent 11 Nov; left before marketing_site ON: docs/design/M95_MARKETING_SITE_LEFT.md | DECISIONS 10 Nov (M95) |
| COP-2 | merged (#993, #994); deploy 11081161 given, waits for deploy + owner ✅ | proof ZIP sent 11 Nov; D: no bug (10 Nov NSE holiday) | DECISIONS 11 Nov (COP-2) |
| COP-3 | draft PR open; waits for CI + merge, deploy + owner ✅ | before / after screenshots at 1440 / 390; no flag, no migration | INBOX 15 Nov |
| M96 | merged (#995-#999, #1002); waits for deploy + owner ✅ | audit first (A1, report), no change before it | INBOX 11 Nov (M96) |
| LIVE-1 | merged (#1006); waits for deploy + owner check of live_trading + ✅ | audit of all gates, then one PR | DECISIONS 11 Nov |
| M97 | merged via #1036 (replaces #1004-#1009, #1017); flag sd_pack OFF; waits for deploy + owner flag + ✅ | spec review against the code first (docs/design/M97_SUPPLY_DEMAND.md) | INBOX 11 Nov (M97) |
| M99 | merged: B0 #1012, B1 #1013-#1016, P2 #1024, P3 #1018, P4 #1019, P6 #1021, P5 + P7 + P2 F&O + P1 via #1036; flags OFF per pack; waits for deploy + owner flags + ✅ | all built as draft PRs: B0 #1012, B1 #1013 (merged) #1014 #1015 #1016, P1 #1017, P3 #1018, P4 #1019, P5 #1020, P6 #1021, P7 #1023, P2 #1024; flags OFF per pack; waits for green CI, merges, deploy and the owner's flag decisions + ✅ | INBOX 11 Nov (M99, M100, M101) |
| WS-FAST | merged via integration-17nov (#1099); waits for the owner's check on the 218-stock list + ✅ (audit 21 Nov) | behind the existing watchlist_screen flag; no new flag | DECISIONS 15 Nov (WS-FAST) |
| SRV2 | in progress (approved 18 Nov "Default yes"; modes ADR-0029): P3 merged 21 Nov (atp-private #21; ATP #1146 agent card, #1149 chart photo image); P2 settings page + P4 positions (ATP side claude/srv2-p2-p4-atp; field list + positions read + P5 parity in the SRV2 session) | one PR per part; parity tests + screenshots; owner ✅ | DECISIONS 18 Nov (SRV2) |
| M86-BR | merged #1107 (18 Nov); waits for deploy + owner ✅ | Book strategies: each book's own rules as bullets (conditions with pages, the book's own signal, what proves it wrong, not checked) under the picker and beside each condition; the read's levels as numbered bands on ATP's chart of the stored candles | INBOX 18 Nov |
| CA-CHAT | merged #1111 (19 Nov), in the 20 Nov deploy (flag `chart_reader`); waits for the owner's check + ✅ (audit 21 Nov) | Analyze a chart: setup dropdown + AI chat window for the trader's own conditions (design default OPEN_QUESTIONS CA-CHAT-Q1) | INBOX 18 Nov |
| CP-CHAT | merged #1132 (20 Nov); waits for deploy + owner ✅ | Copilot answers as a conversation when an AI key is connected; starters never send an unfilled template; inside ui_v2 + copilot_agent, no new flag, no migration; proof docs/design/CP_CHAT_COMPARE.html | INBOX 20 Nov |
| TERM-CON | merged 20 Nov: C0 #1135, C1 #1137, C2 #1139, C3 #1140, C4 #1141 (plan #1134, order #1133); flag `terminal_conclusion` OFF; always-visible panel (owner 21 Nov) in claude/term-con-always; owner approved 21 Nov ("Ho"); TC-Q2 strategy timeframes (owner "Ho" 21 Nov) merged #1145; waits for deploy + the owner turns the flag on + checks the Terminal (desktop + phone) + ✅ | proof docs/design/TERM_CON_COMPARE.html; no migration | INBOX 20 Nov |
| SF-UNBLOCK | merged #1106 (18 Nov); waits for deploy + owner ✅ | Strategy Build: show what each step still needs before Next; save and Start on paper without a backtest; a failed backtest is no dead end | INBOX 18 Nov |
| M88-IMP | merged #1105 (18 Nov, + Fyers order book); waits for deploy + owner ✅ | Journal import: the disabled Import button says why (choose a file / no new trades / already imported) | INBOX 18 Nov |
| BT-DRAW | steps 1, 2a, 2b merged #1108 (18 Nov); 2c (area band) merged #1110 + #1129, deployed 20 Nov; 2d (stop / area run 10 bars past the exit, with prices; owner "ok" 21 Nov) in progress claude/bt-draw-2d; owner check pending | Strategy test chart: draw exactly what the selected strategy uses (areas / levels / structure, its own indicators only) and a plain why-entered / why-exited explanation on every trade | INBOX 18 Nov |
| SFC | APPROVED 19 Nov (plan docs/plans/strategy-first-chart-PLAN.md); P0-P6 merged 19 Nov (#1116, #1121-#1124, #1126, #1127), deployed 20 Nov; flag `strategy_chart` for the owner to turn on; owner's ✅ pending | Strategy-first chart: Strategy Builder drawer + chart Strategy dropdown; one evaluator for chart, paper and live (phases P0-P6) | INBOX 19 Nov |
| PHONE-1 | merged (#1027); waits for deploy + ✅ | the phone layout guard misses sideways scroll inside <main>; fix the 20 pages it finds (Test a strategy, positions, settings, alerts, dashboard, front-page card) and extend the guard in one PR | M99 proof page finding |
| LIVE-2 | merged (#1032); waits for deploy + ✅ | basket + Reverse LIVE on the one switch (same code path as the ticket) | DECISIONS 11 Nov (LIVE-1) |
| B1 (LIVE-1 amended) | merged via integration #1093 (live_owner.org_live_open); waits for ✅ (audit 21 Nov) | server LIVE only for the owner's organisation; others PAPER + broker-app link (B2) | DECISIONS 14 Nov |
| ORD-1 | merged (#1030); waits for deploy + ✅ | Orders tab = today only; PAPER expiry settlement | INBOX 12 Nov |
| PROSE-1 | in progress | root fix + guard, then the inventory per file | claude/prose-hide |
| PROSE-2 | in progress | audit per area (4 agents), then remove per area with tests | claude/prose-clean-* |
| BIZ-1 | audit (14 Nov) | docs/design/ROUTE3_AUDIT.md done; BIZ1-Q1 (per-user LIVE gate) needs the owner's ✅ before B1 | claude/route3-audit |
| BIZ-1b | merged via integration #1093 (flag `broker_book` OFF); waits for the owner's flag + ✅ (audit 21 Nov) | GET /api/me/broker-book + "From your broker" card (flag broker_book OFF) | DECISIONS 14 Nov |
| BIZ-2 | runner S1-S8 merged (#1092), release UI #1100, flag `user_runner`; waits for the runner release + RUN-Q2..Q4 pilot (audit 21 Nov) | runner design in progress | claude/design-user-runner |
| BIZ-3 | deferred - after BIZ-1 / BIZ-2 are done | nothing until then | - |
| P4-1 | not started | Terminal T5 + T6 | - |
| P4-2 | not started | Terminal T4 + what-if / stress test | - |
| P4-3 | in review | Kotak Neo / Groww merged with LIVE gated; connect guides to check | #473, #481 (merged) |
| P4-4 | not started | control bar + profit ladder | - |
| P4-5 | not started | chain history merged (#465, #471); analytics on it | - |
| P4-6 | partly: broker GTT + trigger plans (M75 W-9, audit 21 Nov); iceberg / SIP not built | GTT / OCO / ATO / iceberg / SIP (needs TM-2) | - |
| P4-7 | partly: sector heatmap on the screener board (flag screener_board_views, audit 21 Nov) | sector heatmap | - |
| P4-8 | partly: bar replay on the chart (audit 21 Nov); reader overlay + T7 not built | replay + T7 | - |
| P4-9 | not started | position helpers + AI risk questions | - |
| P5-1 .. P5-5 | not started | last phase (owner decisions) | - |

Statuses: not started / in progress / in review / waiting for owner / done. Max 5 build items "in progress" (R2, owner 26 Oct; was 3):
now P1-2b, P1-4, P1-6.

## Owner tasks (shown in every report until done)
- R2 bucket + key escrow; Telegram bot / SMTP; company registration; lawyer (legal pages, SEBI / static-IP list); Razorpay; Firebase / Play Console; WhatsApp number; Google OAuth credentials.

### AMW-BO — Informational breakout signals

Development branch implements the shared B1/B2 policy and informational publisher. Isolated validation and production data coverage are required before activation. See [AMW Breakout](AMW_BREAKOUT_SIGNALS.md).

Phase 2 development adds opt-in sources, dashboard status, Inbox evidence, scan-local memoization and offline replay. Full CI, browser E2E and real-market validation remain release gates.
