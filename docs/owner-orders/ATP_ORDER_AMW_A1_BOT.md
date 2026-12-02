# ATP order: AMW A1 as a trading bot (PAPER by default, live-chart auto drawing)

Owner, 2 Dec (INBOX, verbatim): "Ha plugin as a trading bot , atp mdhe ghyaycha ahe default active on paper mode, default
on, chart wr auto drawing yayla pahije, live chart wr, indicator strategy pramane, yasathi prompt de, atp code la deto"

Roadmap ID: AMW-BOT (new; add it to docs/ROADMAP.md and the README index in the first docs PR).

---

## PROMPT (ONE message for the ATP code session)

```
TASK (roadmap AMW-BOT): bring the AMW A1 chart-analysis engine (atp-private, plugins/amw-a1-chart-analysis, v0.9.2) into
ATP as a trading bot: ON by default in PAPER mode, drawing its analysis automatically on the live chart, with only the
indicators its strategy uses. Owner words (INBOX 2 Dec): "Ha plugin as a trading bot, atp mdhe ghyaycha ahe default
active on paper mode, default on, chart wr auto drawing yayla pahije, live chart wr, indicator strategy pramane".

READ FIRST: CLAUDE.md, OWNER_RULES.md, docs/ROADMAP.md, docs/WORKING_RULES.md; atp-private CLAUDE.md; this order file;
docs/plans/strategy-first-chart-PLAN.md (SFC); docs/APPROVAL_ONLY_PAPER.md; atp-private
plugins/amw-a1-chart-analysis/{CHANGELOG.md, skills/amw-a1-chart-analysis/references/usage.md, OPEN_QUESTIONS.md}.

STEP 0 - independent audit, then a plan (CLAUDE.md section 6: big spec = review against the code first).
Write docs/plans/AMW-BOT-PLAN.md (inventory REUSE / MODIFY / NEW with file:line evidence, design, phases, tests). Log
every open choice in docs/OPEN_QUESTIONS.md with the default below, then build without waiting (OWNER_RULES A.9).
What exists and must be reused (verified 2 Dec):
  - Private-engine boundary: app/engine_provider/{loader.py, contract.py} (TradeEngineProvider: name, version,
    interface, timeframes, read(EngineRequest) -> EngineResult; INTERFACE_VERSION 1; Area, Swing, StructureEvent,
    Divergence, Signal with entry_zone / invalidation / evidence), the same pattern in app/srv2bot/loader.py and
    app/chart_analyze/provider.py. Only the loader module names atp_private; the host has the package read-only at tag
    ATP_PRIVATE_REF (/opt/atp/private, PYTHONPATH).
  - Closed-bar runner: app/workers/engine_runner.py (due_bar, per-symbol lock, dedupe_key, signals on the read bar
    only), app/workers/trading_worker.py, app/signals_feed/service.py, app/paper/*.
  - Chart: frontend/src/chart/{chartCore.ts, ChartV2.tsx, ChartsPageV2.tsx, ScreenOverlay.tsx} and
    screener/evidence.ts evidenceChartLayers (the server "drawables" shape: series, levels, bands, boxes, markers);
    BT-DRAW rule "draw exactly what the strategy uses, its own indicators only"; chart tokens in styles/tokens.css.
  - Flags: app/platform/controls.py (live_trading OFF, phase0_paper_only derived ON, strategy_chart, ui_v2,
    approval_only_entries).

PART A - atp-private (its own claude/<name> branch + PR; method code never enters the ATP repo):
A1. New package atp_private/amw_a1/ with get_provider(): it runs the plugin IN PLACE from
    plugins/amw-a1-chart-analysis/skills/amw-a1-chart-analysis/scripts (single source; the Claude Code / Claude App
    plugin keeps working unchanged). The scripts use flat module names (market, signals, overlay, technical, waves, ...),
    so import them in isolation (own module namespace, no sys.modules clash with ATP) or run them in a subprocess with
    JSON in / out - choose by measured latency and safety, say which and why.
A2. read(EngineRequest) maps frames -> the plugin's OHLC input (rows t/open/high/low/close keyed by bar CLOSE time,
    as_of = request.as_of, timeframes per plan) and calls analyze() / the ohlc_pipeline discover() + analyze() pair the
    plugin's own replay uses (backtest/a1_replay.py). Output: Signal only when status == SETUP_CONFIRMED on the read bar
    (signal_at == as_of), with entry_zone, invalidation = the structural stop, evidence tokens; plus areas, swings,
    structure events, divergence.
A3. Contract v2 (optional fields, v1 consumers unaffected, like the M75 W-3 optional fields): wave counts (primary /
    alternate: pattern, labelled anchors, status, guide score text, invalidation, live limits), levels (M5 Fibonacci,
    clusters), channels (two-point lines), triangle thrust, setup levels (trigger / invalidation / state), trade plan
    (structural stop, targets = opposing-zone edges; no opposing zone -> owner's 1:3 exit, no_target_reward_risk 3).
    Drawables come from the plugin's own builders (ew_overlay.items, auto_chart.build_items) as (time, price) items
    with a concept key; ATP maps concept keys to tokens.
A4. Settings schema (validated by the package): the plugin's settings and their sources - zone policy
    (max_base_candles 5, validity_close true, spring_window_bars 6, spring_reactivates false), minimum_reward_risk unset,
    no_target_reward_risk 3, structure_model_lookback_bars 375, ew_policy (fib_fit_tolerance 0.05, cluster_tolerance
    0.08, entry_style CONSERVATIVE, break_semantics CLOSED_BAR), rsi_period (read the owner's real dashboard value; never
    assume 14), plans/profiles. No new rule, filter or default target (CLAUDE.md section 3).
A5. Parity: for a fixed BANKNIFTY / NIFTY 1m sample, provider.read on every closed bar == the plugin's a1_replay.py
    walk-forward (same signals, same bars, same prices). No look-ahead test: truncating at any bar changes nothing before
    it.

PART B - ATP (one claude/<name> branch + draft PR per phase; merge when CI is green):
B1. Loader app/amw_a1/loader.py (only module naming atp_private.amw_a1; absent -> feature unavailable with a plain
    reason, nothing else affected). Do not replace or change the existing trade_engine / SRV2 / chart_analyze paths.
B2. Bot = one more engine on the existing closed-bar runner (engine_runner) - same scheduling, dedupe, per-symbol lock,
    data gaps, holiday calendar, ATP's own Upstox app. Default ON in PAPER (see Q1): a deployment row seeded per
    eligible organisation, mode PAPER, user can switch it off. Entries go through the existing paper path and every
    existing gate (approval_only_entries when ON, phase0_paper_only, kill switch). Same code path for LIVE; LIVE only
    when the owner turns live_trading on - never seed or switch LIVE (CLAUDE.md section 4). Exits are never blocked
    (ADR-0004). Lots / legs / strikes / product come only from the user's own settings.
B3. Live chart auto drawing (ui_v2, ChartsPageV2 / ChartCore, mobile too): an "AMW A1" strategy layer, ON by default
    where the bot is ON, sub-toggles Elliott Wave, Alternate count, Fibonacci, Channels, Triangle thrust, Setups,
    Demand-Supply (every zone state incl. swap levels), Market structure, Trade (entry / structural stop / targets).
    Refreshed on every closed bar of the chart's timeframe from the provider's drawables (server-side, one formula
    source); projections dashed, observed solid; provisional labels end with "?". Colours only from tokens: add
    concept tokens mirroring the plugin's palette (plugin overlay.COLORS) for light / dark / colour-blind.
B4. "Indicator strategy pramane": the chart shows only what this strategy uses - the RSI pane (owner's rsi_period) with
    the divergence lines the engine reports; no other indicators are added by the bot layer (BT-DRAW / SFC rule).
B5. User text: signals, not advice (CLAUDE.md section 3): structure / indicator words, no buy / sell / target /
    stop-loss wording, the user's own signals may show symbol and the area as a price range; no ids, model names or
    jargon outside Advanced / admin. Hindi / Marathi not needed in UI (English only).
B6. Bot page in the existing bots area: status (on / off, PAPER), last read bar, today's signals with their plain
    why, open paper positions, the settings above with their source (USER / OWNER_DECISION / PLUGIN_CONVENTION).

TESTS: provider contract tests with a synthetic double (public CI never needs atp-private); runner idempotency and
closed-bar timing; no look-ahead; parity (Part A); paper entry/exit through every gate; LIVE refused while live_trading
is OFF; chart layer renders from a fixture of drawables (Playwright, desktop + phone, before / after screenshots on
one comparison page, at most 10 images per PR); text guard for forbidden words.

DEFAULTS FOR OPEN QUESTIONS (log in docs/OPEN_QUESTIONS.md, continue):
Q1 Who gets "default ON": the owner's organisation ON in PAPER now; USER organisations behind flag amw_a1_bot_users
   (OFF) until the owner turns it on (signals-not-advice / legal review before a wider rollout).
Q2 Symbols: NIFTY and BANKNIFTY (the data the engine was replayed on); more by the owner's choice.
Q3 Plans: the plugin's default profiles (SCALPING, INTRADAY, SHORT_SWING, SWING, POSITIONAL), each switchable.
Q4 Paper instrument for an index signal: whatever the existing engine_runner / trading_worker paper mapping does for
   the private engine's signals; report it, do not invent a new mapping.
Q5 Entry mode: unchanged (approval_only_entries keeps its current value).
Q6 Bridge (A1): in-process isolated import vs subprocess - default subprocess if in-process isolation is not provable.

REPORT (to the owner, Marathi, <= 25 lines): per part done / not done, tests, screenshots page, deploy line and
migration yes / no (migrations only after 15:30 IST once practice starts, DECISIONS 25 Oct), new ATP_PRIVATE_REF tag.
```
