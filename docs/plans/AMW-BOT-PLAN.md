# AMW-BOT plan - the AMW A1 engine as a PAPER trading bot with live-chart drawing

Order: docs/owner-orders/ATP_ORDER_AMW_A1_BOT.md (owner, 2 Dec). Step 0 = this audit against the code, then the phases.
Method code stays in atp-private; this file names only the boundary (CLAUDE.md, atp-private CLAUDE.md).

## 1. Audit (verified on main, 2 Dec)

| What the order assumes | What the code has | Verdict |
|---|---|---|
| Provider boundary | `backend/app/engine_provider/contract.py` (INTERFACE_VERSION 1 at :34; `Signal` :275 with `entry_zone`, `invalidation`, `evidence`, `card`; `EngineResult` :308 with areas / swings / signals / trends / events / divergences; `TradeEngineProvider` :335) and `loader.py` (:50 `_import`, :84 `load`, `set_for_tests` :127) | REUSE |
| Closed-bar runner | `backend/app/workers/engine_runner.py`: `due_bar` :333, per-symbol lock :473-494, `dedupe_key` :376, `_attempt` :592, `_emit` :558 -> `persist_signal_history` (`app/trading/persistence.py:18`). It is **signals only** (its header: "SIGNALS ONLY ... EN-3b adds the bot side") and reads ONE engine (`loader.load()`). | REUSE + MODIFY (engine selection) |
| A bot that turns engine signals into PAPER entries | **Not present.** No deployment / worker path consumes `signal_history` rows of the private engine (EN-3b was never built). The paper path that exists: `app/execution/signal_execution.py execute_signal_for_user` (every gate: kill switch, risk, approval_only, Phase 0 lock). | NEW (B2) - see Q4 / Q7 |
| Chart drawables | `frontend/src/screener/evidence.ts:357 evidenceChartLayers(pack, drawables)` (series, levels, bands, boxes, markers); server packs in `app/screener/evidence_store.py:66`, `app/strategy_v2/plot.py:122` | REUSE (map concept keys) |
| Plugin in atp-private | `plugins/amw-a1-chart-analysis` v0.9.2 on atp-private main; scripts use flat module names (`market`, `signals`, `overlay`, `waves`, ...); entry `analyze.py:182 analyze(data)`; `ohlc_pipeline.py:64 discover(...)`; drawables `auto_chart.py:43 build_items`, `ew_overlay.py:55 items`; palette `overlay.py:9 COLORS`; walk-forward `backtest/a1_replay.py` (indicator gate forced PASS, labelled NOT_EVALUATED) | REUSE in place (A1) |
| Existing AMW work in ATP | `app/workers/amw_breakout_job.py` (AMW-BO, store-only breakout scan) and `atp_adapter.py` in the plugin (ATP's own `sd_zones` from the plugin) | separate; not changed |
| Flags | `app/platform/controls.py` (`trade_engine`, `preopen_charts`, `ui_v2`, `approval_only_entries`, LIVE derived) | REUSE; new `amw_a1_bot`, `amw_a1_bot_users` |

## 2. Design

- **A1 bridge (atp-private `atp_private/amw_a1/`)**: `get_provider()` returning a `TradeEngineProvider`. The plugin's
  flat imports are loaded in a subprocess (JSON in / out) by default (Q6): it cannot clash with ATP's `sys.modules`
  (`market`, `signals`, `overlay` are common names). Measured latency decides whether an isolated in-process loader
  replaces it later.
- **A2 read**: frames -> the plugin's OHLC rows (t = bar CLOSE time, as_of = request.as_of); `analyze()` /
  `discover()` exactly as `a1_replay.py`. A `Signal` only for SETUP_CONFIRMED on the read bar.
- **A3 contract v2**: optional fields (wave counts, levels, channels, setups, trade plan, drawables with concept keys);
  v1 consumers unaffected (`INTERFACE_VERSION` stays 1 for them; v2 fields default empty).
- **B1 loader**: `app/amw_a1/loader.py`, the only module naming `atp_private.amw_a1`.
- **B2 bot**: engine selection in the runner (`trade_engine` stays as it is; `amw_a1` is a second engine row in the
  runner settings, own dedupe model id). The bot side is NEW: a confirmed signal -> `execute_signal_for_user` in PAPER
  through every existing gate; lots / product from the user's own settings; exits never blocked.
- **B3 / B4 chart**: an "AMW A1" layer on ChartsPageV2 / ChartCore built from the provider's drawables (server side),
  sub-toggles as the order lists; tokens per concept (light / dark / colour-blind); RSI pane only.
- **B5 text**: structure words, his own symbol and area range; `language.check` guard.
- **B6 bot page**: in the existing bots area.

## 3. Phases (one PR each; merge when CI is green)

1. A1+A2 (atp-private): bridge + read + contract tests with a synthetic double; parity vs `a1_replay.py` (A5).
2. B1 (ATP): loader + provider contract tests (synthetic double; public CI never needs atp-private).
3. A3 (atp-private) + contract v2 optional fields (ATP).
4. B2a: runner engine selection (signals only, flag `amw_a1_bot`, owner org) - signals appear in the feed.
   Built (claude/amw-bot-runner): `engine_runner.Engine` spec (TRADE_ENGINE keeps every name); `app/workers/amw_a1_bot.py`
   ENGINE with its own settings row `amw_a1_runner`, run-state / dedupe / day-log names, lock prefix, dedupe model id
   `amw_a1/<model>`; the owner organisation's row seeded once in code (NIFTY / BANKNIFTY, bot ON, PAPER). No migration.
5. B2b: the bot side - PAPER entries through every gate (after Q7).
   Built (same PR): each new AMW signal handled once - instrument from the bot row (`bot.instrument` FUTURE / OPTION, option
   fields from the bot row else Trade settings > Options), lots `bot.lots` else Position size, holding / order type from
   Order defaults (the pipeline reads them); approval-only -> ENTRY proposal; New entries not set -> no entry; else
   `execute_signal_for_user` (kill switch, platform controls, PAPER lock, risk) with no broker session; LIVE refused while
   live_trading is OFF; the outcome (`bot.status`, `bot.reason`) on the signal's internal row for the B6 page. See Q9-Q12.
6. B3/B4: chart layer + RSI pane (Playwright, desktop + phone, light + dark).
7. B6 bot page.

## 4. Open choices (docs/OPEN_QUESTIONS.md, defaults applied)

Q1-Q6 as the order states. New from the audit:
- **Q7** The bot side for private-engine signals does not exist yet (EN-3b). Default: build it for AMW-BOT only (B2b),
  PAPER, every existing gate, owner organisation; the existing `trade_engine` signals stay signals-only.
- **Q8** Instrument for an index signal in PAPER: no mapping exists for private-engine signals (Q4's "whatever exists"
  finds none). Default: nothing is invented - the user's own Trade settings decide (instrument / lots / product); while
  they say nothing, the signal is shown and recorded without an entry, and the bot page says what is missing.
