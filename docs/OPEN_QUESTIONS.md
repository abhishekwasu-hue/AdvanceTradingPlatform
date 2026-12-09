# Open questions

Only the OPEN items that are current (token budget, owner 24 Oct: this file stays under 30 KB). Each row has a provisional
decision taken so work continues. When answered: mark it, then move the row to docs/archive/OPEN_QUESTIONS_CLOSED.md.
Older open rows whose provisional default is already in effect: docs/archive/OPEN_QUESTIONS_PROVISIONAL.md. Answered /
closed rows: docs/archive/OPEN_QUESTIONS_CLOSED.md. Both are moved, never deleted - grep them by ID.

Older rows: docs/archive/OPEN_QUESTIONS_CLOSED.md and OPEN_QUESTIONS_PROVISIONAL.md
Answered / closed rows moved on 2 Nov 2026 (and later moves): docs/archive/OPEN_QUESTIONS_ARCHIVE.md
Moved 15 Nov 2026 (the file was ~148 KB, above its 30 KB rule): answered / closed rows to OPEN_QUESTIONS_ARCHIVE.md; every
open row of the sections before the 6 Nov roadmap audit (its default in effect) to OPEN_QUESTIONS_PROVISIONAL.md - still
open, grep by ID. Of those, these wait for the owner: SIG1-1, OKT-9, KN-1, GW-1, P12B-4, CXQ-1..CXQ-10, SXQ-1..SXQ-4, AUD-T8-1, AUD-T6-1, M55Q-1, REVQ-4, M62Q-1, STRATX-Q1, M79Q-1, M68Q-3, M71Q-1, M71Q-3, M71Q-4, M71Q-5, M71Q-2, M72Q-8, M72Q-9, M72Q-10, M72Q-11, M72Q-12, M75Q-1, M75Q-2, M75Q-3, M75Q-4, M75Q-5, M75Q-6, M75Q-7, M75Q-8, M75Q-9, M76Q-1, M76Q-2, M76Q-3, M76Q-4, M76Q-5, M76Q-6, M76Q-7, M76Q-8, M76Q-9, M76Q-10, M77Q-1, M77Q-2, M77Q-3, M77Q-4, M77Q-5, M77Q-6.

## AG-1 multiple agents (owner 3 Nov)
- AG-Q1: how many agents at once? Default: up to 4 in parallel, only for independent work, each in its own worktree;
  the main session reviews and integrates every result.
## Roadmap truth audit (6 Nov 2026)

| # | Question | Provisional default | Where | Status |
|---|---|---|---|---|
| ID-Q1 | The owner's 8 Nov orders "M85" and "M86" reuse IDs that the roadmap already has | They are tracked as M85-J and M86-NB; the owner's words stay verbatim in INBOX | docs/ROADMAP.md | open (default) |
| M86-Q1 | M86 D4: the exit-price fallback can read other orgs' streamed ticks - `market_data/exit_prices.StoredTickPrices` (an organisation with no usable broker session, flag byob_data_tier off) and the worker's own `MarketDataService.get_ltp` read the platform-wide `md:tick:*` keys that every organisation's Phase S stream writes. Key them per credential (an exit then prices only on its own session's last tick or its own broker)? | Unchanged until the owner decides: an exit must always get a price (ADR-0004; owner M87: exits and PAPER safety untouched) | backend/app/market_data/exit_prices.py, backend/app/workers/trading_worker.py | open (default) |
| M86-Q2 | M86 D4: organisation-level stores fed from the organisation's chosen broker credential and shown to every member of that organisation (OI banner collector, market memory / sentiment, option-chain recording, the India VIX gate reading, the data hub's organisation stream for the worker, the per-organisation OI baselines) are kept per TENANT, not per user. Turn them off for organisations with more than one member? | Per tenant (unchanged): one-member organisations are the normal case; with byob_data_tier on they already use each member's own session or nothing | backend/app/workers/trading_worker.py | open (default) |
| M86-Q3 | M86 D4 supersedes LD-10's cross-user candle copy: candles are now one copy per broker SESSION (one user's chart, screener, Copilot share a fetch; another user fetches through his own session). More broker calls per user than LD-10's load test assumed. Accept? | Yes (M86 is the newer owner decision; each user's calls stay inside his own API budget) | backend/app/market_data/shared_candles.py | open (default) |
| M88-Q1 | M88 import: a true old binary .xls (Excel 97-2003) needs a new dependency (xlrd). .csv, .xlsx and the HTML / text ".xls" files broker back-offices save are read without one. Add xlrd? | No new dependency: an old binary .xls gets the sentence "save it as .xlsx or .csv, and import that file" | backend/app/journal/importer.py | open (default) |
| M88-Q2 | M88: imported (and typed) outside-ATP trades now count in the weekly review's totals, setups and history (as they already did in Stats); the discipline score stays ATP-only because no behaviour detector can read an outside trade (no signal, stop moves or fills recorded by ATP). Keep the score ATP-only? | Yes: outside trades in every total, never in the discipline score | backend/app/journal/service.py (manual_review_trades) | open (default) |
| M88-Q3 | M88 "Show on chart": an outside trade is drawn on Daily candles from the shared EOD exchange files (labelled "Daily candles"), because no intraday bar of his own is stored for a trade done elsewhere and M86 forbids another user's broker data. A file row with a date and no time is stored at the start of that day (India time); pairing within that day follows the file's row order. | Daily only; date-only rows as stated | backend/app/journal/trade_chart.py, importer.py | open (default) |
| ID-Q2 | The owner's 8 Nov "M88" (shared daily AI report) reuses the id already used for the 8 Nov Journal import | Tracked as M88-R (report) and M88-J (Journal import); the owner's words stay verbatim in INBOX | docs/owner-orders/INBOX.md | open (default stated) |
| M91-Q1 | M91 W4: when he turns the alert on (or chooses a new screen), are the stocks already matching alerted? | No: the first check is the baseline; only stocks that newly enter the matches after it are alerted (once, while they stay matched) | backend/app/screener/watch_screen_routes.py `_alert_new` | open (default) |
| M91-Q2 | M91 W3 / W4: a list is checked (and so alerted) only while it is on screen - should a closed list also be checked on bar close for its alert? | No (the order: "Lists not on screen are not run"); the alert box says "Checked while this list is open, when a new bar closes" | frontend/src/chart/watchScreen.ts `ScreenChecker` | open (default) |
| M91-Q3 | M91: a screen that ranks symbols against each other (Rank / PercentileRank) has no one-stock answer for the chart (C2 could not hold) | Listed in the dropdown, not choosable: "(not for lists)" with the reason; every other own screen works | watch_screen_routes.py `_usable` | open (default) |
| M91-Q4 | M91 W2: while a screen orders the rows, dragging a row to reorder is off (the display order is the screen's); the Terminal's docked watchlist shows the Screen row but its rows open the Terminal's own chart without the overlay | Drag off with the hint "Choose Screen: None to reorder the list"; Terminal unchanged | frontend/src/chart/WatchlistPanel.tsx | open (default) |
| M93-Q1 | Screen audit S1: a weekly (on 1h screens: daily) context bar counts as closed only at the next Monday 00:00 IST (`runtime.bar_close` / `_DURATION`), so on the week's last session and all weekend the screens read the previous week's trend; 6 Nov results change (HDFCLIFE, NHPC, HINDALCO shown; AXISBANK missed) | Default: fix - a week (and a day) is closed at its last session's close (15:30 IST); one shared change with a truncation test; needs the owner's yes (trading-logic change) |
| M93-Q2 | Screen audit: VCP pivot - spec B3 says the base high, the code (vcp.py) uses the last contraction's high (Minervini's own pivot); 37 of 45 ATP breakouts closed inside the base | Default: follow the spec (base high), as the spec is the owner-approved text; alternative: keep the code and change the card / spec wording |
| M93-Q3 | Screen audit S2 / S3: index volume - daily index volume is 0 (Darvas / Livermore / Weinstein pass "0 >= 0"; the other breakouts never match an index, silently) and intraday zero-volume bars (no future bar) are averaged as traded volume | Default: a 0 / missing volume counts as "no volume data": the volume rule is not checked and the result says "volume not available for this index" (never a silent pass or a silent no-match); the fundamentals screens likewise say "no figures stored" |
| M93-Q3a | M93-Q3 build: a screen that reads volume (the `volume` field, VWAP, OBV, MFI, RelVolume, RelVolumeTOD, SessionVWAP, WaveVolumeLower) on a symbol whose volume part has no value on the last bar is "Not checked: volume not available" as a whole - also when the volume part sits in one OR branch and another branch would match | Default: as built (never a silent pass; ScreenQL has no "skip one condition" rule) |
| M93-Q3b | M93-Q3 build: which conditions are "volume conditions" in the breakout engine. Not applied without volume data, with the note "Volume not available: the volume condition was not applied.": `vol_mult`, `tod_vol_mult`, the intraday VWAP agreement (`vwap_agree`) and the VCP dry-up (`vcp_vol_dryup`). B14 Volume breakout (volume IS the screen) is "not checked" instead | Default: as built |
| M93-Q3c | M93-Q3 build: scope is the screener (screen runs, library, history, alerts, watch lists, breakout page). Strategy templates keep the old rule (a missing volume fails the confirmation) and charts keep the index's 0 - a change there is trading logic. The shared `runtime.resample` now keeps a bucket with no volume data missing (was 0) for every caller | Default: strategy templates follow the screener only on the owner's yes |
| M93-Q3d | M93-Q3 build: an index is recognised by name (the F&O index names, SENSEX / BANKEX, and the platform's stored index names such as INDIA VIX); a sector index outside that list keeps its 0. The result row's note is shown to every user (it is the decision's "says so", not a new feature behind `ui_v2`) | Default: as built |
| SCR-FIX-I1 | M93 audit spec gap: the 15m NR7 / 15m expansion / 5m volume screens have no session clock, so the 09:15 bar can break the previous session's last bar (an overnight gap). A session clock would be a new rule on a structure screen (the chart is read as one continuous unit) | Default: keep as built (pinned by tests/test_scr_fix_intraday_breakouts.py); a session filter only on the owner's yes |
| M94-Q13 | M94 R3 profit give-back: the day peak is per organisation (like the daily loss P&L it reads), not split by PAPER / LIVE | Default: per organisation, as the daily loss limit |
| M94-Q14 | M94 R3: raising the give-back % later in a day where it was already reached does not lift that day's refusal (switching the check off does) | Default: the refusal stays for the day |
| M94-Q15 | M94 S4 / S5 Top / Bottom Reversal: the move from the open is measured in ATRs ($move_atr), not percent (a percent has no exact mirror, so Bottom Reversal could not equal the mirror of Top Reversal) | Default: ATR, Not set |
| M94-Q16 | M94 S5: hammer and shooting star made a mirror pair (exact reflections, checked bar by bar; no existing screen uses them) | Default: as built |
| M94-Q17 | M94 S12 Key Levels: "the session before the previous" read with Lag(high/low, 1)@1d equals the previous session on a session's last bar (the pinned @1d rule); PDC / PDH / PDL stay on the previous session on every bar | Default: as built |
| M94-Q18 | M94 templates: the optional intraday time window is the user's existing Trade-settings window (New entries from / until, Not set), not a window inside each template (that needs TimeOfDay and its flag) | Default: the Trade-settings window |
| M94-Q19 | M94 templates: values the study gives no number for (H8 stretch, H9 / H10 buffers, H10 touch zone) are 0 = "no condition"; a true "ask before running" needs a template-settings editor that does not exist yet | Default: 0 = no condition, shown under the reference-values label |
| M94-Q20 | M94 templates: defaults with no source in the spec - H8 / H10 "within" 12 bars (C6's default), H10 touch look-back 12, H6 exit look-back 1 bar | Default: as built, labelled reference values |
| M94-Q21 | M94 H2 / H3 (ABCD): the trigger is "close above the recent high" (the spec's cross happened before C was confirmed and never fired); once per setup | Default: as built |
| M94-Q22 | M94 H2 / H3: C must come after B (swing direction up and the swing high at or above the session high) - else a straight run whose higher low came before B fired | Default: as built |
| M94-Q23 | M94 H1 (Fallen angel): the base is read on the bars before the signal bar and inside the session (a break no longer widens its own base) | Default: as built |
| M94-Q24 | M94 H1-H5 defaults with no number in the spec: base_n 5, base_atr 1.0 (a tightness limit has no "0 = none"), expiry 12, turn_n 1, exit_n 1 (labelled reference values) | Default: as built |
| M94-Q25 | M94 not built in H1-H5: T1's optional support evidence (would show developer text) and the flags' "new 1-minute and new 5-minute high together" (needs two timeframes) | Default: left out of M94 |
| M99-P2-Q1 | M99 P2 trade-management options (trail by swing / ATR / average, no new extreme, bars in the trade) run on a template bot that trades the symbol it reads; a future (its levels are transplanted) and an option (its levels are on the underlying) are refused in a plain sentence for now | Default: the symbol itself only; futures / options in a follow-up PR on the same `management_step` - built in the follow-up (a future and a single option; a structure stays refused) |
| M99-P2-Q2 | M99 P2: no second partial exit for the H templates - a part is booked through the ExitRules scale-out (M99 P7, #1023); a break-even "after the partial" is not built (the existing break-even at an R multiple stays) | Default: as built |

## M94: Intraday pack spec review (10 Nov, docs/design/M94_INTRADAY_PACK.md)

| # | Question | Provisional default | Where | Status |
|---|---|---|---|---|
| M94-Q1 | Where is the order's "Intraday" group? The library has method x setup axes; templates are families A-G (schema pins `^[A-G]`) | Library: new source `intraday` + an "Intraday" filter chip, screens filed on their real method / setup; templates: new family H "Intraday"; both behind flag `intraday_pack` | app/screener/taxonomy.py, app/strategy_templates/schema.py, routes.py | open (default stated) |
| M94-Q2 | Study values in another market's units (share counts, a currency amount, float) | Not set; the run asks; the help shows only the unit-free hint | docs/design/M94_INTRADAY_PACK.md §3-§4 | open (default stated) |
| M94-Q3 | A parameter the study gives no number for | The existing ATP function default where one exists (e.g. `tod_vol_mult` 1.5), editable; else Not set | app/screener/breakouts/params.py | open (default stated) |
| M94-Q4 | Pre-open bars (09:00-09:08) are not shown to exist in any broker feed by the code | Gap from the session's opening price vs the previous close; pre-open volume / high / low only where the data has pre-open bars, else "not available" | app/screener/breakouts/session.py | open (default stated) |
| M94-Q5 | Circuit Watch: which brokers' quote band fields first | Upstox and Zerodha first; others "not available from your broker" | app/brokers/models.py `Quote` | open (default stated) |
| M94-Q6 | Level exits (VWAP, session high / low, previous close) and partial exits | Build target rule TEMPLATE_LEVEL (one level per deployment, migration) in PR-6; partial exits on deployments not built in M94 | app/strategy_templates/exits.py | open (default stated) |
| M94-Q7 | Intraday time windows | An optional "only between" window per template, Not set (whole session); the study's segment as a hint | app/screener/registry.py `TimeOfDay` | open (default stated) |
| M94-Q8 | Profit give-back: how the day's peak is measured | Peak of closed + open P&L as ATP sees it on each worker cycle and entry check; no minimum peak; resets next trading day; entries only | app/risk_engine/risk_limits.py | open (default stated) |
| M94-Q9 | Position-size calculator reference value | Not pre-filled; "reference 1 % (study: at most 2 %) - edit before use" as a hint; nothing saved without Save | app/execution/position_size.py | open (default stated) |
| M94-Q10 | Footer wording differs from the existing info line | The order's exact sentence on M94 surfaces only; the existing line stays elsewhere | app/study/snapshot.py `INFO_LINE` | open (default stated) |
| M94-Q11 | 5-level market depth has no consumer among the 25 items | Not in M94; a separate roadmap item if wanted | app/brokers/*.py `get_quote` | open (default stated) |
| M94-Q12 | Short counterparts (New Day Low, Bottom Reversal, Turbo Breakdown) | Own ids so the list shows them by name; text generated by the mirror rule and tested equal | app/screener/library.py `mirror_of` | open (default stated) |

## LIVE-1: one live switch (owner order 11 Nov, BINDING; PR `claude/live-1-one-switch`)
| ID | Question | Default (provisional, until Abhi answers) |
|---|---|---|
| LIVE-1-Q1 | Two-factor step-up before creating / resuming a LIVE bot (only when the team owner set `require_mfa_for_live`, always for a platform admin) - a LIVE gate or account security? | Kept as account security (it also guards broker logins); not a LIVE switch |
| LIVE-1-Q2 | Verified email for LIVE (operator setting EMAIL_VERIFICATION_REQUIRED) and the SEBI algo id (ALGO_ID_REQUIRED_FOR_LIVE), both off by default | Kept: identity / regulatory facts, like "his own signed-in broker"; not LIVE switches |
| LIVE-1-Q3 | A team owner can still deny one member `trading:live` (Team page scopes) | Kept as a team permission; every USER now has it by default |
| LIVE-1-Q4 | Screener "then" action Auto LIVE (N1 execution core) has no LIVE order path at all | Stays refused (no path is built; not one of the named order paths); the reason now says "live trading is switched off" only when it is |
| LIVE-1-Q5 | F&O ticket, basket and Reverse LIVE | The ticket's LIVE path is #1002 (it reads `live_owner.org_live_open`, which is now the one switch); the basket and Reverse follow once #1002 merges (LIVE-2) |
| LIVE-1-Q6 | The stored organisation list of `live_trading` (former "LIVE for organisations") | Kept stored, owner-only route kept; it decides nothing and the admin list no longer shows it |
## M96-Q1 (changed): the F&O ticket's LIVE path (PR `claude/m96-ticket-live`)
| ID | Question | Default (provisional, built) | Where | Status |
|---|---|---|---|---|
| M96-L1 | The Phase 0 static guard (tests/test_z10c_order_paths.py rule 2, "no API route reaches a broker ENTRY") vs the order to build the ticket's LIVE path now | One named exception, `POST /api/paper/fno/order` (ROUTES_REACHING_BROKER_ENTRY), with this order as its reason; `fno_ticket.place` is GATED (no other caller can obtain a broker); runtime: live_trading OFF / the lock ON refuse | tests/test_z10c_order_paths.py | open - owner's ✅ before merge |
| M96-L2 | Limit / SL / SL-M and "wait for my price" on LIVE | Owner 24 Nov ("LIVE Limit pathva"): a LIVE Limit goes to his broker at HIS price, only when the price has reached it (fills there or better; unfilled in the router's poll window it is cancelled at the broker). SL / SL-M and a waiting LIVE order stay refused in a plain sentence | app/paper/fno_ticket.py `live_ask_errors`, app/execution/router.py order_style LIMIT | decided 24 Nov (Limit); SL / SL-M open |
| M96-L3 | Which broker when he has several signed in (the ticket has no account picker) | Exactly one signed-in own session; more than one is refused in a plain sentence | app/paper/fno_ticket.py `_own_session` | open (default stated) |
| M96-L4 | "LIVE never pre-selected unless he saved it as his own default" - no such saved setting exists | PAPER always pre-selected; no new setting added | frontend/src/fno/ticketModel.ts `newDraft` | open (default stated) |
| M96-L5 | A bought option with no stop of his own: the pipeline sizes against a one-tick stop, which LIVE would send as a broker stop | No broker stop unless he entered one (`protective_stop`) | app/execution/signal_execution.py | open (default stated) |

## SPOT-13N: the Terminal's one spot and the days left (owner bug 13 Nov, `claude/fix-terminal-spot-source`)

| # | Question | Provisional default | Where | Status |
|---|---|---|---|---|
| SPOT-1 | Days left: the chain's OI banner counts calendar days (Trade compute_dte, M96 "AS IS"); the context bar and the "Days to expiry" card count trading days (B3, DECISIONS 24 Oct). | The banner stays Trade's, unchanged (coordinator, M96 binding); ATP's own labels name their unit: "Expiry in 2 trading days", card "2 trading days". | `optionChain/model.ts` `tradingDaysText` | open (default stated) |
| SPOT-2 | When a live tick stops counting, and when the spot says "as of". | A tick this tab has not heard for 30 s goes out (the LTP read returns); the bar's spot says "as of <time>" once older than 60 s or while the market is closed. | `terminal/spot.ts` `TICK_FRESH_MS`, `SPOT_AS_OF_AFTER_MS` | open (default stated) |
| SPOT-3 | The chart's last-price tag vs the spot. | No separate "last candle" label: every timeframe's forming bar now takes the one spot whenever it is newer than the bar's start, so the tag is the spot; only a 1-minute candle newer than the spot shows its own close. | `chart/timeframes.ts` `foldLive` (unchanged) | open (default stated) |

## FN6-R1: Route 1 user runner (14 Nov, docs/design/USER_RUNNER.md, PR `claude/design-user-runner`)

| ID | Question | Default (provisional, until answered) | Status |
|---|---|---|---|
| RUN-Q1 | Lawyer: does Route 1 fit the tech-savvy client exception (NSE/INVG/67858 I(h), NSE/INVG/69255 §14) when ATP supplies the runner software and the strategy DSL? Does ATP need RA registration / exchange empanelment for its templates? | Route 1 for users; owner LIVE only on his words | open (lawyer) |
| RUN-Q2 | Pilot machine for the runner | a separate small Linux VPS with its own static IP; PAPER only | open (owner) |
| RUN-Q3 | First broker in the runner | Upstox only (the user's own Upstox app and key, never ATP's app) | open (owner) |
| RUN-Q4 | Where a user's PAPER runs | on ATP's server as today; the runner's PAPER mode for the pilot and a pre-LIVE dry run | open (owner) |
| RUN-Q5 | New entries while the runner cannot reach ATP | paused after a grace period (runner setting); exits, stops and square-offs always continue (ADR-0004; same principle as trading_worker.py:24-25) | open (default stated) |
## BIZ-1: Route 3 audit (owner order 14 Nov, docs/design/ROUTE3_AUDIT.md; PR `claude/route3-audit`)

| # | Question | Provisional default | Where | Status |
|---|---|---|---|---|
| BIZ1-Q1 | LIVE-1 (11 Nov): `live_trading` ON = every user may go LIVE through ATP's server; Route 3 (14 Nov): no other user's LIVE through the server. | Route 3 narrows LIVE-1: with the switch ON, server LIVE only for the owner identity; every other user PAPER + "Trade in your broker app". Order-path change - not built before the owner's ✅. | ROUTE3_AUDIT §2, step B1 | open |
| BIZ1-Q2 | "Free or Basic plan". | One free plan shown as "Basic"; the stored id `free` stays (no data change). | ROUTE3_AUDIT §3, step B6 | open |
| BIZ1-Q3 | Brokers with no verified pre-filled order link (all but Zerodha today). | The button opens the broker's own site / app with the order facts shown in ATP to copy; a URL is never guessed. | ROUTE3_AUDIT §1c, steps B2-B4 | open |
RUN-Q2, RUN-Q3, RUN-Q4 answered by the owner on 14 Nov: moved to docs/archive/OPEN_QUESTIONS_ARCHIVE.md.

| ID | Question | Default (provisional, until answered) | Status |
|---|---|---|---|
| RUN-Q1 | Lawyer: does Route 1 fit the tech-savvy client exception (NSE/INVG/67858 I(h), NSE/INVG/69255 §14) when ATP supplies the runner software and the strategy DSL? Does ATP need RA registration / exchange empanelment for its templates? | Route 1 for users; owner LIVE only on his words | open (lawyer) |
| RUN-Q5 | New entries while the runner cannot reach ATP | paused after a grace period (runner setting); exits, stops and square-offs always continue (ADR-0004; same principle as trading_worker.py:24-25) | open (default stated) |
| RUN-Q6 | Angel One data terms in the runner: in ATP they are "pending" (docs/BROKER_DATA_TERMS.md:22, :56). In the runner the user's bars / LTPs come from his own SmartAPI session onto his own machine for his own use - is that within Angel One's API terms? | the pilot (owner's own account) goes ahead; confirm with Angel One in writing / the lawyer (with RUN-Q1) before any other user's runner | open (verify) |
| RUN-S8-1 | Index strategies on the runner read the index's own volume; ATP's worker replaces it with the near-month future's (docs/design/RUNNER_PARITY.md D3). | add the future-volume step to the runner feed in a later step; until then it matters only for an index strategy that reads volume | open (default stated) |
| RUN-S8-2 | The VIX gate's readings are captured by ATP's worker only; on the runner a user who set his own VIX numbers gets the gate's fail-safe (bullish index entries paused) (RUNNER_PARITY.md D4). | capture the reading on the runner from his own broker in a later step | open (default stated) |
| BIZ1-Q4 | Angel One Publisher / Fyers API Connect buttons: formats seen only in search extracts (broker hosts blocked for the research session, 15 Nov). | Not built; copy sheet. Re-check on the official pages (browser or allowed host), then add the builder + tests. | BROKER_DATA_TERMS "Other brokers: pre-filled order research" | open |

## SRV2: 15M SRv2 port (18 Nov, DECISIONS 18 Nov SRV2)
| ID | Question | Default | Where | Status |
|---|---|---|---|---|
| SRV2-Q1 | Where do the bot's PAPER positions and exits run? A = Trade's own PAPER engine (open_multi_leg_trade, manage_open_trades, trade_monitor, its own trades store) inside ATP's worker, shown read-only in ATP; B = ATP's trades table with Trade's exit rules rewritten for it | A (AS IS: the exits stay Trade's code; B rewrites them) | atp-private docs/SRV2_PORT_DESIGN.md | open (default; build continues on A) |
| CA-CHAT-Q1 | Analyze a chart: setup dropdown + AI chat (owner 18 Nov). Shape? | One "Setup" dropdown on the page (My method for the owner only, the book strategies with their rules, "My own conditions"); below the result a chat box on the SAME chart: the trader writes his conditions in plain words, the AI answers each one as met / not met / unclear with the evidence and marks it on the chart; the user's own AI key; cost per message shown; answers pass the signal-language guard (no buy / sell / target words); one thread per analysis, kept in My analyses. Built after the strategy-flow and journal fixes. | INBOX 18 Nov | decided 18 Nov "default yes" (DECISIONS) |
| SRV2-Q5 | Automatic with Vision on, but Vision does not answer (no key, timeout, error): enter or skip? | Skip: "Vision agrees" cannot be read from a Vision that did not answer (atp-private sets `vision_fail_action = skip` for auto; Trade's own default is `ignore`) | atp-private srv2/modes.py, PR #21 | open (default) |
| SRV2-Q6 | Automatic with a gray Vision verdict (neither agree nor disagree) | Trade's own `half` rule AS IS: advice only, the entry is at his full dashboard lots | atp-private (Trade vision/gate.py) | open (default) |
| SRV2-Q7 | The Telegram card's chart photo needs plotly + kaleido + a Chrome in the backend image (Trade: plotly~=7.0, kaleido 1.x); without them the chart is reported unavailable | Yes, in its own small image PR after P3 (the image grows by the Chrome download; checked against the image size budget) | backend/Dockerfile, requirements | open (default) |
| SRV2-Q9 | P5 end-to-end parity: no stored day has the option chains, prices and the bot's own trade rows, so a replay with the same legs and exits cannot be built from stored data (atp-private docs/SRV2_P5_PARITY.md lists what is already proven) | After the deploy, run Trade's bot and ATP's port in PAPER on the same day; export both stores after the close and compare signals, cards, legs and exits row by row | atp-private #23 | open (default) |
| UPX-TB-Q1 | Upstox TradeButton (pre-filled order in Upstox; owner "Default yes" 19 Nov, after checking Upstox's docs). Checked 19 Nov: TradeButton is only in an old Upstox blog post (upstox.com/market-talk/integrate-app-using-tradebutton/ - a JS button with an `apiKey`, login by UCC + trading password + year of birth, i.e. the old API); the current API documentation (all 260 pages of its sitemap) has no TradeButton, publisher or pre-filled-order page. Building on it would be a guess. | Not built. The "Trade in your broker app" copy sheet stays for Upstox (with the cash-product fix, PR claude/cash-product); orders through ATP keep using his own Upstox API app (the LIVE path, his switch). Build only if Upstox confirms in writing that TradeButton works on the current API (owner or Upstox support). | upstox.com docs | open (default stated) |
| CP-CHAT-Q1 | With the AI key, an answer that ATP's rules built and the AI worded (no planner) still carried its rule sections (a grid of cards) under the AI's own words. Keep them on screen or fold them? | Folded under "Details" (the AI words already say them; the code-drawn tables and a strategy draft card stay on screen). Rule answers without a key unchanged. | INBOX 20 Nov (CP-CHAT) | decided 21 Nov "Default yes" (DECISIONS) |
| CP-CHAT-Q2 | The "Market analyst" answer style (Settings > AI) wrote fixed "## Summary ..." sections. Keep the old sectioned style as a third choice? | No: "Market analyst" now replies as a chat (same market words); "Simple words" unchanged. The section index stays only on a long answer (1,500+ characters). | INBOX 20 Nov (CP-CHAT) | decided 21 Nov "Default yes" (DECISIONS) |

## TERM-CON: Terminal "Conclusion" panel (20 Nov, docs/plans/terminal-conclusion-PLAN.md; plan only, waits for the owner)
| ID | Question | Default | Where | Status |
|---|---|---|---|---|
| TC-Q1 | Show how many readings agree / conflict? | Yes, as the confluence meter (counts with glyphs); no score, no weighting | PLAN 3.3, 6A | decided 20 Nov "Default yes" (DECISIONS) |
| TC-Q2 | Which chart timeframes does the panel read? | The Terminal chart's own TF plus every TF his own saved strategies on this symbol use; each shown separately, never merged | PLAN 3.2 | decided 20 Nov "Default yes" (DECISIONS) |
| TC-Q3 | AI summary: on tap or automatic at every refresh? | On tap ("Summarise", cost shown); never automatic | PLAN 3.4 | decided 20 Nov "Default yes" (DECISIONS) |
| TC-Q4 | Where does the panel sit? | In the "Option seller" and "Quick trade" layouts under the chain (desktop) and a "Conclusion" phone tab; other layouts add it from Layout tools | PLAN 6 | superseded 21 Nov: always shown on every layout (DECISIONS 21 Nov) |
| TC-Q5 | SEBI: how strong may the one lean cue (▲ / ▼ / ◆) look? | Chip-sized, always with "Lean" and its count ("3 of 4"), majority of readings only, tie = sideways; never a hero arrow or "signal" word; legal check before LIVE | PLAN 6A | decided 20 Nov "Default yes" (DECISIONS) |
| NEXT-Q1 | "pudhil kaam kr" (21 Nov): every queued item is built and waits for the owner (deploy / flags / ✅; list in docs/design/ROADMAP_TRUTH_21NOV.md). Which build next? | P2-8 Journal v2, the parts not on main (J2 20-second check-in, J3 reviews, J4 My proof, J5 if-then plans + process goals, J6 delivery), audit against app/journal first; draft PRs, no merge before the owner's ✅ (order file rule). Phase 4 items wait for phases 2-3 (R5). | INBOX 21 Nov | decided 21 Nov "Default yes" (DECISIONS) |

## TPL-TF: Templates card - the trader picks the chart timeframe (21 Nov, DEF-0)
| ID | Question | Default | Where | Status |
|---|---|---|---|---|
| TPL-TF-Q2 | "Show on a chart" (the how-it-works sheet) and its chart overlay still start on the template's first timeframe when he has not picked one (a drawing only; no strategy is set up). | Kept; with his pick the chart opens on it. | frontend/src/strategyTemplates/HowItWorks.tsx, POST /api/strategy-templates/{id}/overlay | open (default) |

## AMW-BOT: AMW A1 as a PAPER trading bot (2 Dec, docs/plans/AMW-BOT-PLAN.md; Q11 closed by B6 - the bot page - and moved to docs/archive/OPEN_QUESTIONS_CLOSED.md)

| ID | Question | Default | Where | Status |
|---|---|---|---|---|
| AMW-BOT-Q1 | Who gets "default ON" | The owner's organisation ON in PAPER now; user organisations behind flag `amw_a1_bot_users` (OFF) until the owner turns it on (signals-not-advice / legal review first) | order Q1 | default applied |
| AMW-BOT-Q2 | Symbols | NIFTY and BANKNIFTY (the data the engine was replayed on); more by the owner's choice | order Q2 | default applied |
| AMW-BOT-Q3 | Plans | The plugin's default profiles (SCALPING, INTRADAY, SHORT_SWING, SWING, POSITIONAL), each switchable | order Q3 | default applied |
| AMW-BOT-Q5 | Entry mode | Unchanged: `approval_only_entries` keeps its current value | order Q5 | default applied |
| AMW-BOT-Q6 | Bridge | Subprocess with JSON in / out (no `sys.modules` clash with the plugin's flat module names); in-process only if isolation is proven and measured faster | order Q6 | default applied |
| AMW-BOT-Q7 | The bot side for private-engine signals (EN-3b) does not exist | Build it for AMW-BOT only (PAPER, every existing gate, owner organisation); the existing `trade_engine` signals stay signals-only | audit | default applied |
| AMW-BOT-Q8 | Instrument / lots for an index signal in PAPER (order Q4: no existing mapping found) | Nothing invented: his own Trade settings decide; while they say nothing the signal is shown and recorded without an entry and the bot page says what is missing | audit | default applied |
| AMW-BOT-Q13 | Where the chart layer reads the owner's AMW A1 settings (profile, `rsi_period`) while B2 (runner) is not merged | Platform control `amw_a1_runner`, the signal engine runner's shape (`user_id`, `symbols`, `engine_settings`) - `app/amw_a1/chart.py SETTINGS_KEY`; B2 stores there (or changes that one constant); `rsi_period` not set = no RSI pane, never 14 | B3 (claude/amw-chart-layer) | default applied |
| AMW-BOT-Q14 | Which shapes a chart shows | Only the drawables of the chart's own timeframe, keyed by ATP's timeframe keys ("5m", "1h", as `Area.timeframe`; areas / timeframes never merged); a timeframe the engine does not read shows the layer bar with "AMW A1 does not read this timeframe"; all nine sub-toggles start ON | B3 | default applied |
| AMW-BOT-Q9 | The stop level on the bot's order (every ATP order needs its strategy's stop: the risk check and the contract plan refuse one without) | The engine's own structural invalidation (the method's stop); the read bar's close as the price reference; no target added (his exit settings / the B3 trade plan later). A signal without an invalidation is recorded, no entry | B2b | default applied |
| AMW-BOT-Q10 | LIVE for the AMW bot | Same pipeline, but the bot hands in no broker session: a bot row set to LIVE is refused (while live_trading is OFF by the PAPER lock; when ON, "no broker adapter"). Wiring a LIVE broker session waits for the owner's explicit words | B2b | default applied |
| AMW-BOT-Q12 | Whose account a user organisation's bot runs for (once `amw_a1_bot_users` is on) | Its first active OWNER-role member, PAPER; the row is created once and never changed by code | B2a | default applied |
| AMW-BOT-Q15 | When the Daily / 1H / 15M AMW A1 charts go to Telegram through Vision (owner 4 Dec) | On each new AMW A1 signal: one row, three charts, one Vision call each on his own key; his switch is his Vision on + its Telegram channel on; without a key the charts still go with the reason (BOT-VISION-Q1); a signal older than 30 minutes is not sent | B8 (claude/amw-vision-telegram) | decided 4 Dec "3 ho" (DECISIONS 4 Dec) |
| BOT-VISION-Q6 | When does an AI lesson (from a reading the market proved wrong) start to be used? | Only after his own "Use it" tap in the Bot view scorecard; an automatic exam gate (T5: replay the stored readings with and without the lesson) comes as a later step | BOT-VISION plan T5 / T7 | default applied (V5) |
| BOT-VISION-Q7 | How the market judges a reading | Closed bars AFTER the reading's bar: the alternate's cancel swing closed beyond first = right, the primary's first = wrong, neither within 300 bars = undecided (an operational number, `JUDGE_MAX_BARS`) | BOT-VISION plan T7.2 | default applied (V5) |
| BOT-VISION-Q1 | Who pays the AI call of the Vision button | His own AI key only (BYOK, like today's Vision); without a key the chart and the plan still go to Telegram, without the AI notes |
| BOT-VISION-Q2 | Numbers in the Telegram plan | His bot's own settings (entry trigger, stop, targets, lots), shown as today's Vision report shows a proposal; the AI only marks each part ✅ / ⚠️ / ❌ and never proposes a level |
| BOT-VISION-Q3 | Button when the bot has no setup now | Allowed: a reading of the current chart; the plan line reads "No setup now - reading only" |
| BOT-VISION-Q4 | AI as a filter on his alerts ("alert me only when the AI's independent reading agrees"), per bot - notifications only, never orders | Off: every alert comes, with the AI's verdict on it; the switch is his, per bot |
| BOT-VISION-Q5 | Which cases teach the AI (examples in the call) and which examine it (the no-regression exam) | Examples: his ✅ charts; plus (owner 2 Dec, "self training") the AI's own lessons from readings the market proved wrong, marked as the AI's own, live only after they pass the exam, removable by one tap; the exam: his ✅ charts, the answer keys (K-A..K-E, book keys, golden cases) and market-proved readings |
| BOT-VISION-Q8 | R4 watchman / R5 review: who turns them on, how often, where | Off by default; each user turns them on himself (Settings > Advanced > Background chart reviews, his own key and caps). Watchman: one call per newly closed bar of an open bot trade, Telegram only when the state changes (holds / weakening / broken), daily-bar bots not watched; review: once per bot trade closed within 6 hours, shown in the journal entry and the Bot view | BOT-VISION plan R4 / R5 | default applied (V6) |

## TERM-PAYOFF: Terminal Payoff tab, live and in colour (owner 4 Dec, "Smjle nahi, and make it attractive and colourfull, dynamic pay off")
| ID | Question | Default | Where | Status |
|---|---|---|---|---|
| TERM-PAYOFF-Q1 | What "dynamic" means | The chart follows the spot and his live prices (re-read as they change) and a day slider shows the line on any day from today to the expiry; hovering / touching the chart reads the P&L at that price. No strike dragging on his own positions (read only) | claude/payoff-dynamic | default applied |
| TERM-PAYOFF-Q2 | Today's (T+0) line | Valued from each leg's live price (its IV solved from it), P&L counted from his entry price, so the line at the spot is his open P&L now; until every leg has a live price the line uses the entry prices and the panel says so | claude/payoff-dynamic | default applied |
| TERM-PAYOFF-Q3 | Positions and a basket together | His positions on the live canvas first; the existing expiry comparison (positions vs basket) below it | claude/payoff-dynamic | default applied |
| OF-Q1 | OPT-FIT: LIVE approval from Telegram - (a) web + authenticator only; (b) Telegram Approve for LIVE only after he arms "LIVE approvals from Telegram" once per trading day on the web with his authenticator code, plus a second "Confirm LIVE" tap; (c) Telegram Approve alone. PAPER: Approve alone | (b) | OPT-FIT P5 | default (order) |
| OF-Q2 | OPT-FIT: IV high / low | ATM IV percentile >= 50 = high (a setting) | OPT-FIT P1 | default (order) |
| OF-Q3 | OPT-FIT: credit sold-strike placement | First listed strike beyond AMW A1's invalidation; hedge width = his Options Builder setting | OPT-FIT P1 | default (order) |
| OF-Q4 | OPT-FIT: direction source - the coded AMW A1 provider (order text) or the order 15 vision decision | the coded AMW A1 provider; the vision option trade stays in the vision report; one input adapter | OPT-FIT P1 | default (plan)  SUPERSEDED by order 16 point 6: input = the vision decision |
| OF-Q5 | OPT-FIT: LIVE entry legs - MARKET (today) or LIMIT at the re-quote +/- his slippage | LIMIT for entries; unwind and exits unchanged (never blocked) | OPT-FIT P5 | default (plan) |
| OF-Q6 | OPT-FIT: when an AMW A1 signal counts as "target reached" (no engine state exists) | a closed bar reaches AMW A1's own first plan target | OPT-FIT P1a | default (plan) |
| OF-Q7 | OPT-FIT: "bought strike near the area" (long call / put, debit spreads, risk reversals, spread vs option) | the listed strike nearest the area edge closer to the price | app/option_fit/method.py near_area | default (P1) |
| OF-Q8 | OPT-FIT: range edges for no-direction structures (the vision answer has no range field) | the reading's area below the price (its low) and above the price (its high) | app/option_fit/vision.py | default (P1) |
| OF-Q9 | OPT-FIT cross-check: when a vision number counts as different | more than 1 % (at least 1 rupee) from option_fit's number for the same structure | app/option_fit/check.py | default (P1) |
| OF-Q10 | OPT-FIT: ratio spread / ladder strikes (the order names the structures, not their strikes) | sold strike(s) per the strike rule; the bought strike one spread width nearer the price; the ladder's second sold strike one width further | app/option_fit/method.py | default (P1) |
| OF-Q11 | OPT-FIT: a level exactly between two listed strikes | the strike further from the price for a sold strike (lower for puts, higher for calls); the lower one otherwise | app/option_fit/method.py nearest | default (P1) |
| OF-Q12 | OPT-FIT P3: the vision reading's direction (up / down) differs from the AMW A1 signal's side that triggers the bot | no structure is proposed; the bot's reason says so (a no-direction read is still proposed) | app/workers/amw_a1_bot.py _propose_structure | default (P3) |
| OF-Q13 | OPT-FIT P3: which order shape a method structure is placed as | the executor's own strategy when the shape is the same (bull put / bear call spread, iron condor / butterfly, short / long straddle / strangle: its holding and exit rules apply); other several-leg structures as a custom leg set (payoff-priced; held intraday as the executor does today); one-leg structures through the single-option path | app/option_fit/order.py | default (P3) |
| OF-Q14 | OPT-FIT P3: the bot's instrument "Option structure" with his approval mode "Place for me" | always a proposal: the entry trigger stays in his hand (order: "the owner's Approve tap places") | app/workers/amw_a1_bot.py | default (order) |
| OF-Q15 | OPT-FIT P3: the bot set to Live with the instrument "Option structure" | still a proposal; his Approve places the legs on Paper, as every approval does today, and the card says "as a PAPER order" (LIVE-1 forbids a per-feature Live refusal; Live approval is P5) | app/workers/amw_a1_bot.py | default |
| OF-Q16 | OPT-FIT P4: the bot switch "Exit at the reading's levels" (`chart_exit`, default off) | applies to multi-leg structures only (the position monitor's group exit). A one-leg "structure" (e.g. a short put) keeps only his premium stop; a no-direction structure (e.g. an iron condor) has no invalidation side, so it gets no level exit. The levels are the vision reading's invalidation and first projection as the fit used them (scaled for SENSEX), fixed at the approval | app/workers/amw_a1_bot.py::chart_exits, app/trading/position_monitor.py::chart_exit_reason | default |

## AMW-P13: terminal chart declutter (5 Dec, ATP_ORDER_AMW_P13.md; waits for the G0 APPROVED)
| ID | Question | Default | Where | Status |
|---|---|---|---|---|
| P13-Q1 | The count roles (larger / forming), AMBIGUOUS + deciding level, key highs / lows and zone states are not in the provider output today | Add one optional "chart_reading" block to the provider contract (interface stays 1) and fill it in atp-private from the engine's own top-down result; the terminal never computes swings | contract + atp-private | default |
| P13-Q2 | Policy values (labels_per_100px, mobile value, max_label_chars, min_chart_height) | Desktop 1.5 labels per 100 px, phone 1 per 100 px, 18 characters, 320 px phone chart height; ATP platform settings | frontend chart layer | default |
| P13-Q3 | TD1.1 says "the selected timeframe": the engine draws a count only on the timeframes it reads (INTRADAY 1h / 15m / 5m) | D2 provisional default (owner, G0 round 1): 1D count drawn and used as higher-TF context; other timeframes keep "Counts on ..." | AMW layer | default |

## AMW-V15: vision round 2 (order 15; code ATP PR 1233 + atp-private PR 71; waits for the owner's APPROVED)

| ID | Question | Default | Where | Status |
|---|---|---|---|---|
| V15-Q1 | Track grading when the projection and the invalidation are both touched inside one bar (order inside a bar is unknown) | LOSS | atp-private amw_vision/track.py | default |
| V15-Q2 | When does a stored WAIT plan count as "became READY" | A later read gives TRADE_NOW for the same plan, or lists it with Q4_status READY (same type, setup ID, side) | track.py | default |
| V15-Q3 | Where the horizon and the per-instrument expiry are kept (ATP has no such settings) | In the AMW A1 runner settings, "vision" block: horizon 2 sessions, expiry NEAREST; an edit screen later, only on the owner's word | app/amw_a1/vision_r2.py | default |
| V15-Q4 | Do the re-proof reads enter the track record | No: only the live bot's reads are stored and graded | vision_proof.py | default |
| V15-Q5 | Which zero-range (O=H=L=C) bars are flagged as "gap" | Every one in the table, not only the trailing ones | amw_vision/frames.py | default |
| V15-Q6 | The host cannot push the proof to the private data repo (read-only key) | The owner adds a one-time WRITE deploy key (~/.ssh/trade_data_rw) to the private data repo; until then `atp.sh vision-proof` leaves a .tar.gz to send | deploy/atp.sh | default |
| V15-Q7 | R:R: ATP has no R:R setting | Sent to the model as "not given"; nothing invented | vision_r2.owner_settings | default |

## AMW-V16: order 16 corrections (vision data; code ATP PR 1243 + atp-private PR 71)
| ID | Question | Default | Where | Status |
|---|---|---|---|---|
| V16-Q1 | Output format of the SENSEX trade from the NIFTY read | `plan.options.SENSEX` with the same fields as `plan.option` | atp_private amw_vision inputs/output | default |
| V16-Q2 | HV window | 20 closed daily bars, close-to-close, annualised (252) | amw_vision/supply.hv | default |
| V16-Q3 | ATM IV percentile window | the recorder's own last capture per past session, up to 252 sessions; fewer = the count is shown | amw_vision/supply.atm_iv_history | default |
| V16-Q4 | Events before expiry | "not given": ATP has no event calendar; a source only on the owner's word | amw_vision/supply.with_vol | default |
| V16-Q5 | Track record: a closed trade with P&L exactly 0 | LOSS (WIN only when rupees > 0) | atp_private track.grade_option | default |
| V16-Q6 | Track grading: trailing, break-even and time exits | not simulated yet (stop / target / invalidation / target switch only); shown as "not simulated" | atp_private track.grade_option | default |

## VISION-LIVE (owner PRIORITY ORDER 7 Dec; ATP PR 1253, atp-private PR 73)
| ID | Question | Default (provisional) | Where | Status |
|----|----------|-----------------------|-------|--------|
| VL-Q1 | CHECK read: how much of the plan goes in | the current plan trimmed to areas / invalidation / deciding / projections | live.trim_plan | default |
| VL-Q2 | A plan nobody answered | NOT REVIEWED (in force; the system keeps running) | live_store | default |
| VL-Q3 | Event c "projection reached" | the first projection only, once per plan | watcher | default |
| VL-Q4 | Event b reference side | measured from the plan's reference close (beyond = crossed away from it) | watcher.beyond | default |
| VL-Q5 | 15m bars for event b | built from the 1m bars, closed bars only | watcher | default |
| VL-Q6 | Margin lines | on CHECK messages only; none on FULL / REVISE | live | default |
| VL-Q7 | Correction window / button life | a reply counts as a correction within 30 min of [Correct]; buttons expire after 3 days | live_store | default |
| VL-Q8 | Owner's chart photo | sent to the model as JPEG; images kept for the newest 3 corrections, text for the last 20 | live_store | default |
| VL-Q9 | Voice note | answer "voice not set up yet" (owner: speech-to-text DEFERRED) | inbound | owner order |
| VL-Q10 | Fix 1 (owner 9 Dec): the vision caps are ON again (FULL 1 / REVISE 3 / CHECK 4) - does the own-key spend cap (default $1 a day, below one read) still stop a vision read? | No: the vision caps are the limit of the vision reads; the own-key daily / monthly spend cap never stops one (spend is still metered and shown on every message). `no key` / vision off still stop it | app/amw_vision/live.py | default |
| VL-Q11 | Fix 1 (3): "daily chart image: last 120 bars" - the drawn chart only, or also the clean image the model reads? | The drawn charts (album) only; the model keeps its clean images and the OHLC table (>= 250 daily bars) unchanged, so its reading inputs do not change | atp-private amw_vision/draw.py | default |
| VL-Q12 | Fix 1 (2): where do the level tags go with only 8 % empty space right of the last bar? | In the right gutter beside the chart (the price axis moves to the left), next to the last-price tag, each at its own price; never over candles or the price tag; the font shrinks to fit | atp-private amw_vision/draw.py | default |
| VL-Q13 | Fix 1 wording: SL / T1 / Buy / Sell on the owner's own vision charts and card vs CLAUDE.md section 3 (no buy / sell / target / stop-loss wording on signals) | The owner's order applies to his owner-only vision surfaces (flag `amw_vision`, owner Telegram); every user / public surface keeps section 3 (DECISIONS 9 Dec) | - | default |
| VL-Q14 | Owner addendum (hedged net-credit only): may the owner's own per-DTE allowed list in his settings still name another structure? | Yes - his explicit list for a DTE bucket decides that bucket; when he lists none, option_fit offers only the hedged net-credit set (bull put / bear call spread, iron condor / butterfly) and the vision prompt v1.9 offers only that set (DECISIONS 9 Dec) | - | default |

## CH-EW: Elliott wave drawing tools + chart screenshot (owner 8 Dec, `claude/chart-ew-tools`)
| ID | Question | Default (provisional, built) | Where | Status |
|---|---|---|---|---|
| EW-Q1 | "Correction wave": only A-B-C, or the whole corrective family | Impulse + Correction A-B-C + Triangle A-B-C-D-E + Double (W-X-Y) and Triple (W-X-Y-X-Z) combination; a diagonal uses the Impulse tool | charting/drawings.ts | default |
| EW-Q2 | Magnet for wave points | ON by default for the wave tools only (each point goes to the high or low of the candle clicked, the nearer one); a Magnet switch in the drawing tools turns it off; other tools unchanged | charting/toolsBinding.ts | default |
| EW-Q3 | Screenshot content | the chart as shown (candles, layers, drawings) + a header with symbol, timeframe and time (IST); no watermark; Download PNG, Copy, Share (phone) | chart/chartScreenshot.ts | default |
