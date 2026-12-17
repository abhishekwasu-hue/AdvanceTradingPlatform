# Owner orders - short index

One line per order and its roadmap ID. Status lives in docs/ROADMAP.md (rule R4); the long history of this index is in
README_HISTORY.md. INBOX.md (every instruction, verbatim) and DECISIONS.md are append-only: grep by date or ID.

| # | Order | File | Roadmap | Short status |
|---|---|---|---|---|
| 0 | Step 0: repo state; CLAUDE.md | ATP_HANDOVER_PACK.md | - | done |
| 1 | Font size | ATP_HANDOVER_PACK.md §1 | - | done |
| 2 | Option chain analysis + charts | ATP_HANDOVER_PACK.md §2 | P1-4 (J2) | partial |
| 3 | F&O workspace | ATP_SESSION_FNO_WORKSPACE.md | P1-6, P1-7 | partial |
| 4 | Default watchlists | ATP_HANDOVER_PACK.md §4 | P1-3 | built; sync ON is an owner step |
| 5 | AI Copilot | ATP_HANDOVER_PACK.md §5 | P2-2 | partial |
| 6 | AI keys + page tours (Master Order 2) | ATP_HANDOVER_PACK.md §6 | P2-2, P2-6 | partial |
| 7 | Front page P3 | ATP_HANDOVER_PACK.md | - | done (#329) |
| 8 | Full UX audit + additions (Master Order 3) | ATP_SESSION_UX_AUDIT_MASTER.md | P2-1, P2-6 | partial |
| 9 | Ready-made dish, daily rhythm, plans (Master Order 4) | ATP_SESSION_GROWTH_MASTER.md | P2-4, P5-2 | partial |
| 10 | Analyze a chart | ATP_HANDOVER_PACK.md §10 | P2-5 | built, flag OFF |
| 11 | Strategy Lab, idea -> code / scan, compliance, signal language | ATP_HANDOVER_PACK.md §11 | P2-3 | partial |
| 12 | Idea library templates | ATP_SESSION_IDEA_LIBRARY.md | P2-3 | partial |
| 13 | Strategy template library | ATP_SESSION_STRATEGY_TEMPLATES.md | P2-3 | partial |
| 14 | Wave / correction templates (G1-G12) | ATP_SESSION_WAVE_TEMPLATES.md | P2-3 | partial |
| 15 | Settings redesign + connect AI in one paste | ATP_SESSION_SETTINGS_REDESIGN.md | P2-2 | partial |
| 17 | Production readiness | ATP_SESSION_PRODUCTION_READINESS.md | P3-1 .. P3-5 | partial |
| 18 | Chart interaction + colour (v2) | ATP_SESSION_CHART_AND_COLOUR.md | P1-1, P1-4 | colour done (#447); chart core in progress |
| 19 | Trader review + day-one trader test | INBOX 2026-10-23 | P1-3 | test done (#470); production check pending |
| 20 | Trading terminal master order (Part 6 superseded by row 21) | ATP_SESSION_TERMINAL_MASTER.md | P1-5, P1-7, P2-7, P4-2 .. P4-9 | partial |
| 21 | The ATP Trading Terminal (T1-T7) | ATP_SESSION_TRADING_TERMINAL.md | P1-6, P4-1, P4-2, P4-8 | T1 in review (#493) |
| - | Login error message + `atp.sh reset-password` | ATP_HANDOVER_PACK.md §8d | - | see history |
| - | Google sign-in | ATP_HANDOVER_PACK.md | P5-3 | waiting for the owner (OAuth credentials) |
| - | Login under load (LD-9) | CI | P3-2 | open |
| - | Roadmap (one plan, rules R1-R6) | ROADMAP.md (docs/ROADMAP.md) | all | binding since 24 Oct |
| - | Copilot chart reading (CP-V, CV1-CV13) | ATP_ORDER_CP_V.md | CP-V | fixed spec ✅ (CP_V_SPEC.md); build after DATA-H |
| - | Token budget rules TB-1..TB-9 | INBOX 2026-10-24 | all | binding since 24 Oct |
| - | Combined exit (CX1-CX7) + strategy exits at entry (SX1-SX8) | ATP_ORDER_CX_SX.md | P1-6c, P1-6d | review first |
| - | Trader protection F1-F8 | ATP_ORDER_TRADER_PROTECTION.md | TP-1..TP-8 | after Phase 1 |
| - | Colour accents CA1-CA5 (✅ desktop) + phone CA6-CA8 | ATP_ORDER_UI_H_CA.md | UI-H-CA | #534 |
| - | Dark mode contrast DM1-DM5 | ATP_ORDER_UI_H_DM.md | UI-H-DM | after #534 |
| - | P2-F every feature 100% functional on production (FN0-FN7) | ATP_ORDER_P2F_FUNCTIONAL.md | FN0-FN7 | FN0 first |
| - | Journal v2 J1-J6 | ATP_SESSION_JOURNAL.md | P2-8 | waiting for a free slot |
| - | Modern trading-app look UX-1..UX-10 | ATP_ORDER_UX2.md | UX-2 | UX-1 first |
| - | Numbers first, text on demand U1-U6 | ATP_ORDER_UX11.md | UX-11 | PR 1 primitives + guard |
| - | Numbers first, logical colour (whole-app pass) | ATP_ORDER_UX11B.md | UX-11b | audit re-verify, then PR 1 C1 + C6 |
| - | Professional palette (colour_v3) | ATP_ORDER_UX14.md | UX-14 | colour_v3 tokens + comparison page |
| - | M45 Multi-broker accounts MB-0..MB-9 | ATP_ORDER_M45_MULTI_BROKER.md | M45 | design note ✅ (M45_MULTI_ACCOUNT.md); build MA-1..MA-6 next |
| - | Screener audit + fix pack A-E (27 Oct) | ATP_ORDER_SCR_FIX.md | SCR-FIX | A-E merged 28 Oct (#614, #619, #618, #613, #620) |
| - | No platform defaults in order placement / risk (28 Oct) | ATP_ORDER_DEF0.md | DEF-0 | PR 1-4 merged; deploy after #641 (acceptance fix) + owner ✅ |
| - | Trading Brain BR-0..BR-3 (28 Oct) | ATP_ORDER_TRADING_BRAIN.md | BR-0..BR-3 | filed; review in docs/design/BR_REVIEW.md for the owner's ✅; plan only until BR-0 |
| - | UI standards audit fix pack A / B / C (28 Oct) | ATP_ORDER_UI_STD.md | UI-STD, UI-STD-C | superseded by UI-28 (file kept) |
| - | Consolidated UI order U1-U7 (28 Oct; replaces the separate UI orders of 27-28 Oct, UI parts) | ATP_ORDER_UI_28OCT.md | UI-28 | filed; owner 29 Oct: SEBI parked, U4 palette + noise sweep first; audit table docs/design/UI_STANDARDS_AUDIT.md; first report next |
| - | Complete audit: verify -> grade -> differentiate (28 Oct) | ATP_ORDER_AUDIT_28OCT.md | AUD-V1..V7, AUD-G1.1..G1.7, AUD-G2.1..G2.5, AUD-T1..T9 | filed; verification in docs/design/AUDIT_28OCT.md; V next |
| - | Autopilot fix pack (28 Oct) | ATP_ORDER_AP_FIX.md | AP-FIX | stub - full text awaited from the owner |
| - | Copilot fix pack (28 Oct) | ATP_ORDER_CP_FIX.md | CP-FIX | stub - full text awaited from the owner |
| - | OI banner v2 (28 Oct) | ATP_ORDER_OI_V2.md | OI-V2 | stub - full text awaited from the owner |
| - | Prices everywhere / after hours (28 Oct) | ATP_ORDER_PX_1.md | PX-1 | stub - full text awaited from the owner |
| - | Terminal rebuild (30 Oct) | ATP_ORDER_TERM2.md | TERM-2 | filed; step 1 next |
| - | Copilot + Strategy builder redesign (30 Oct) | ATP_ORDER_CP_SB_UX.md | CP-UX, SB-UX | filed; after TERM-2 |
| - | Charts + Terminal consolidation (30 Oct, + addendum) | ATP_ORDER_CT_1.md | CT-1 (Terminal parts in TERM-2) | filed |
| - | Full ATP review (30 Oct) | ../reviews/ATP_FULL_REVIEW.md, ../design/REV1_PLAN.md | REV-1 | approved 30 Oct; strategy-test additions S1-S6 |
| - | M55 full audit response (30 Oct; text kept private - security) | owner upload / private repo | M55 | approved 30 Oct, in progress |
| - | Sidebar show/hide + Terminal panel resizing (30 Oct) | ATP_ORDER_M57_M58.md | M57, M58 | not started |
| - | Copilot reading card + Analyze a chart (30 Oct) | ATP_ORDER_M59.md | M59 | not started |
| - | Sidebar / tabs rationalisation (30 Oct) | ATP_ORDER_M60.md | M60 | approved, not started |
| - | Option chain OI / PCR tab fixes (30 Oct) | ATP_ORDER_M61.md | M61 | not started |
| - | Trading journal made working (30 Oct) | ATP_ORDER_M62.md | M62 | not started |
| - | Feature inventory: production truth + build / hide / merge (30 Oct) | ATP_ORDER_M63.md | M63 | Phase 0 |
| - | Order-time risk checks (30 Oct) | ATP_ORDER_M64.md | M64 | not started |
| - | Engine takeover: Trade engine inside ATP (31 Oct) | ATP_ORDER_M66.md | M66 | in progress |
| - | Universal trade settings: no pre-chosen trading defaults (31 Oct) | ATP_ORDER_M68.md | M68 | in progress |
| - | Permanent fix for broker API limits (31 Oct) | ATP_ORDER_M71.md | M71 | in progress |
| - | AI Copilot rebuild - trader-friendly, grounded agent (1 Nov) | ATP_ORDER_M72.md | M72 | not started |
| - | Sign-in page: Google + Facebook login (1 Nov) | ATP_ORDER_M73.md | M73 | not started |
| - | "Continue with your broker" sign-in (1 Nov) | ATP_ORDER_M74.md | M74 | not started |
| - | Copilot trading workspace + no-navigation rule (1 Nov) | ATP_ORDER_M75.md | M75 | not started |
| - | Copilot workspace: advanced facilities + mistake-proofing (1 Nov, + amendment) | ATP_ORDER_M76.md | M76 | not started |
| - | Save the Copilot study as PDF / PNG / CSV (1 Nov) | ATP_ORDER_M77.md | M77 | not started |
| - | M75 W-1 follow-up: band label legibility (1 Nov) | ATP_ORDER_M78.md | M78 | merged #850; deploy + ✅ |
| - | Engine takeover: port engine-snapshot-v2, supersedes v1 (1 Nov) | ATP_ORDER_M79.md | M79 (with M66) | in progress |
| - | Admin feature flags: truthful status badge (1 Nov) | ATP_ORDER_M80.md | M80 | in progress |
| - | Copilot "Today's read" card: true state (1 Nov) | ATP_ORDER_M82.md | M82 | merged #858; deploy + ✅ |
| - | Market pulse: one Read now (1 Nov, addendum to M82) | ATP_ORDER_M83.md | M83 | merged #858; deploy + ✅ |
| - | Advanced analysis reads symbol / timeframe from the chart (2 Nov) | DECISIONS.md | M84 | in progress |
| - | Book-knowledge chart reader in Copilot: Abhi card + independent book-strategy cards (3 Nov) | ATP_ORDER_M86.md | M86 | in progress - now |
| - | Upstox Analytics Token asked once (2 Nov; overseer M84) | ATP_ORDER_M85.md | M85 | in progress - next |
| - | Easy login + step-by-step guide for every broker (2 Nov) | ATP_ORDER_BRK1.md | BRK-1 | in progress |
| - | Hide theory text (30 Oct) | ../reviews/PROSE_INVENTORY.md | PROSE-1 | in progress |
| - | Intraday pack: 12 scanners, 10 templates, 3 risk tools (10 Nov) | DECISIONS.md 10 Nov (M94) | M94 | merged, waits for deploy + flag |
| - | Front door + link preview: explain the app on the shared link and the login page (10 Nov) | DECISIONS.md 10 Nov (M95) | M95 | merged, waits for deploy + flags + owner ✅ |
| - | Audit every pre-built screen (48) on real data, annotated charts (9 Nov) | DECISIONS.md 9 Nov (M93) | SCR-AUDIT | in progress |
| - | Book-study scanners + strategy templates, pack upgrades (11 Nov) | DECISIONS.md 11 Nov (M99) | M99 | in progress |
| - | Business model: Route 3 for all users now (signals, orders on the broker's own page), Route 1 runner = Pro, paid VPS set-up; Route 2 deferred (14 Nov) | DECISIONS.md 14 Nov (BIZ-1..3), ../design/ROUTE3_AUDIT.md | BIZ-1, BIZ-2, BIZ-3 | audit |
| - | "From your broker": read-only broker positions / holdings / orders (14 Nov "Ho") | INBOX.md + DECISIONS.md 14 Nov (BIZ-1b) | BIZ-1b | draft PR |
| - | Watchlist screens: saved results, no re-check while the market is closed, fewer broker calls, progress (15 Nov) | DECISIONS.md 15 Nov (WS-FAST) | WS-FAST | in progress |
| - | Port the Trade bot "15M SRv2" AS IS, owner-only (15 + 18 Nov) | DECISIONS.md 18 Nov (SRV2) | SRV2 | in progress |
| - | Copilot chat feel: a real conversation when an AI key is connected, no empty template sent (20 Nov) | DECISIONS.md 20 Nov (CP-CHAT) | CP-CHAT | in progress |
| - | Terminal "Conclusion" panel: one view of chart, OI, positions, orders, his signals and events (20 Nov) | DECISIONS.md 20 Nov (TERM-CON), ../plans/terminal-conclusion-PLAN.md | TERM-CON | merged, flag OFF |
| - | AMW A1 as a trading bot: PAPER by default, live-chart auto drawing (2 Dec) | ATP_ORDER_AMW_A1_BOT.md | AMW-BOT | plan |
| - | Vision button on each bot: logic on the chart, AI-annotated chart + plan on Telegram (2 Dec) | ../plans/BOT-VISION-PLAN.md | BOT-VISION | building |
| - | AMW order 14: AMW A1 vision analyst (5 Dec; order text private in trade-data handover/amw_ew/ATP_PROMPT14_amw_vision_analyst.md) | (private) | AMW-VISION | V0 audit + build; Opus (owner 5 Dec); order 15 round 2 (private: trade-data handover/amw_ew/ATP_PROMPT15_vision_round2.md) corrected by order 16 (private: ATP_PROMPT16_corrections_vision_optfit.md): prompt v1.5, NIFTY read only + SENSEX trade by ratio, option-P&L grading; Telegram OFF until APPROVED |
| - | AMW P13: terminal chart declutter + visible wave count (5 Dec) | ATP_ORDER_AMW_P13.md | AMW-BOT | layout APPROVED (G0 round 2b, 6 Dec); count NOT approved - round 3 |
| - | AMW G0: chart gate - Q1-Q6 review before prompts 12 / 13 chart code (5 Dec) | ATP_ORDER_AMW_G0.md | AMW-BOT | round 2b (6 Dec): layout APPROVED, count NOT approved; coded engine shadow only; round 3 fixes 1-6 at a slow pace (order 16: fix 4 minimum width dropped) |
| - | OPT-FIT v2: option structures from the AMW A1 reading + Telegram approval (5 Dec; supersedes v1) | ATP_ORDER_OPT_FIT_V2.md | OPT-FIT | order 16 (6 Dec): input = the vision decision, cross-check, P1-P4 built continuously (draft PR + tests each); owner APPROVED only before PAPER on and before LIVE |
| - | Other projects on the ATP host share its Caddy (5 Nov) | ../deploy/HOSTINGER_RUNBOOK.md 5a | OPS-SHARE | done |
| - | Today: add GIFT NIFTY, INDIA VIX on the right (7 Dec) | INBOX 2026-12-07 | TODAY-GIFT | merged (#1249), deploy pending |
| - | G0 round 3: "Merge 69" (7 Dec) | INBOX 2026-12-07 | AMW-BOT | merged (atp-private #69) |
| - | G0 round 3 NOT approved; round 4 fixes 1-5 (7 Dec) | INBOX 2026-12-07 | AMW-BOT | done (kept; round 4 NOT approved) |
| - | G0 round 4 NOT approved; round 5 fixes 1-4, Q103 accepted (7 Dec) | INBOX 2026-12-07 | AMW-BOT | done (fixes 1, 3, 4 kept; round 5 NOT approved) |
| - | G0 round 5 NOT approved; round 6 fixes 1-5 + blind random NIFTY holdout (7 Dec) | trade-data handover/amw_ew/ATP_G0_round6_order.md | AMW-BOT | in progress |
| - | PRIORITY: vision analyst live on Telegram first (steps 0-9; G0 round 6 + OPT-FIT P1+ frozen) | trade-data handover/amw_ew/ATP_PRIORITY_vision_live_first.md | AMW-VISION | in progress |
| - | Holdout = 2022-01 -> 2024-12 only; lock removed from all other data (7 Dec) | Trade claude/holdout-2022-2024 + atp-private claude/holdout-2022-2024 | AMW-BOT | in progress |
| - | AMW engine fix: diagonal readings, ambiguous largest structure, running-flat down-weight everywhere, same list as SRv2 (14 Dec) | trade-data handover/amw_ew/AMW_ENGINE_FIX_missing_diagonal.md | AMW-DIAG | Step 0 (root cause), then build (gate waived 15 Dec) |
| - | AI credit out must not stop AMW A1: engine read on chart + Telegram (tagged), correction / upload, PAPER trading continues (15 Dec) | INBOX 2026-12-15 | AMW-FALLBACK | build |
| - | Elliott wave drawing tools + settings + chart screenshot (8 Dec) | INBOX / DECISIONS 8 Dec | CH-EW | in progress |

Other closed rows (Upstox OAuth redirect, broker field map, `users.ai_language`): README_HISTORY.md.
| - | Investing repo audit: which ideas / code can come into ATP (12 Dec) | INBOX 12 Dec; docs/research/INVESTING_AUDIT.md | INV-A | owner: build all 5 in order (12 Dec); all 5 merged (#1300-#1304), backfill command #1305; waits for deploy |
| - | Volume profile + OI profile on the chart, copied from the Trade code (13 Dec) | INBOX 13 Dec | VP-OI | in progress |
| - | AMW A1 in the Copilot chart reader (13 Dec) | INBOX 13 Dec | CP-AMW | merged #1311; waits for deploy |
| - | AMW A1 in the Copilot reader: the AI read as a second option, "keep both" (13 Dec) | INBOX 13 Dec | CP-AMW-AI | in progress |
| ATP_ORDER_TPL_CLEAN.md | Strategy templates production grade and book-based (13 Dec) | INBOX 13 Dec | TPL-CLEAN | Step 0 APPROVED 14 Dec; Steps 1-5 building |
| ATP_ORDER_SCR_CLEAN.md | Find setups (screener) production grade and book-sourced (14 Dec) | INBOX 14 Dec | SCR-CLEAN | Step 0 APPROVED 14 Dec; building |
| ATP_ORDER_PLAIN_NAMES.md | Plain names for every scan and template; grouped by what it does (14 Dec; replaces "group by book") | INBOX 14 Dec | NAMES | waits on TPL-CLEAN Step 3 / SCR-CLEAN Step 2 |
| ATP_ORDER_SIGNUP.md | Sign-up / access: Closed / Code / Open, request -> approve -> invitation link (14 Dec) | INBOX 14 Dec | SIGNUP | Step 0 APPROVED 14 Dec; building |
| ATP_ORDER_AI_KEY.md | Platform AI key never for users; every user on his own AI key (14 Dec) | INBOX 14 Dec | AI-KEY | building |
| ATP_ORDER_CAPTCHA.md | CAPTCHA on: Cloudflare Turnstile, CSP, widget, server checks (14 Dec) | INBOX 14 Dec | CAPTCHA | building |
| ATP_ORDER_COMBINED_CLOSE_MSG.md | One close message per multi-leg position; severity by problem (14 Dec) | INBOX 14 Dec | CLOSE-MSG | building |
| ATP_ORDER_SLIP_ZERO.md | Closed positions with their stop; zero software slippage (14 Dec) | INBOX 14 Dec | SLIP-ZERO | building (Step 0 APPROVED 14 Dec) |
| (chat, INBOX 14 Dec) | Premium floor only for SHORT options, Rs 1 NIFTY / Rs 5 SENSEX (14 Dec) | INBOX 14 Dec | PREM-FLOOR | folded into EXIT-ONLY |
| ATP_ORDER_EXIT_ONLY.md | A position closes only by his stop / his target / expiry at the close (14 Dec) | INBOX 14 Dec | EXIT-ONLY | building (Step 0 APPROVED 14 Dec) |
| ATP_ORDER_ORDERS_RANGE.md | Orders tab: today by default, date range, exact counts (14 Dec) | INBOX 14 Dec | ORD-RANGE | building |
| ATP_ORDER_LIVE_CHART.md | Chart stuck on Loading prices; live like a broker chart; stale plan chip (14 Dec) | INBOX 14 Dec | LIVE-CHART | Step 0 + building |
| - | Engine must follow the Vision prompt (same decisions); defaults PAR-D1..D5 accepted (15 Dec) | INBOX 2026-12-15 | AMW-PARITY | build |
| - | Engine self-review R1-R10 + auto FIX + report card; AI reviewer later (15 Dec) | INBOX 2026-12-15 | AMW-SELFREVIEW | after AMW-PARITY |
| - | Telegram engine-read chart: one trend line + own structure per timeframe, no label off its candle, AMW-MAP layers (17 Dec) | INBOX 2026-12-17 | AMW-TG | build |
| - | AMW engine checklist; the engine works by it (17 Dec) | INBOX 2026-12-17 | AMW-CHECK | checklist written; CHK-Q1..Q3 |
