# OPT-FIT v2: P0 plan (option structures from the AMW A1 reading + Telegram approval)

Order: docs/owner-orders/ATP_ORDER_OPT_FIT_V2.md (owner 5 Dec). Started on the owner's "1 yes" (6 Dec).
Status: PLAN ONLY. No OPT-FIT code until the owner writes APPROVED. Roadmap: OPT-FIT.

Paths: ATP backend = `backend/app/`; atp-private = `AP/`; plugin scripts = `AP/plugins/amw-a1-chart-analysis/skills/amw-a1-chart-analysis/scripts/` (`PL/`).
Line numbers are from the audit on 6 Dec (ATP main fac9ef22).

## 1. What exists today (audited)

### 1a. AMW A1 output that reaches ATP

| Field the order needs | Where it is produced | Reaches ATP today? |
|---|---|---|
| Signal side (buyer / seller) | `engine_provider/contract.py:326-351` Signal.side | yes |
| Signal entry zone (low, high) | Signal.entry_zone (PriceRange :155) | yes |
| Invalidation (structural stop) | Signal.invalidation; AP `amw_a1/__init__.py:133` = the zone's distal edge (`PL/analyze.py:302`) | yes |
| Signal state SETUP_CONFIRMED | AP `amw_a1/__init__.py:125-126`: a Signal exists only when SETUP_CONFIRMED on this bar | yes (implicitly) |
| Areas / zones with state | Area :166-183 (side, state, band, timeframe) | yes |
| Plan targets (opposing-zone edges) | `PL/intelligence.py:102-128` trade_plan.targets (up to 3) | **no**: dropped by AP `amw_a1/_child.py:72-78` |
| "No opposing zone" rule | `PL/analyze.py:343` (clearance_status NO_OPPOSING_ZONE_AHEAD, one target at the owner's no-target R:R) | **no** |
| Market-structure state (up / down / range) | ChartReading.trend (AP `amw_a1/readings.py:28-44`) | **no**: ATP contract has no ChartReading, so the provider drops it (:138) |
| Primary / alternate wave counts + invalidation | `PL/analyze.py:112-130`; ChartReading.invalidation / alternate_* | **no** (same reason) |
| "Target reached" state | not produced anywhere (statuses: WAIT, NO_SETUP, INVALIDATED, SETUP_CONFIRMED, `PL/market.py:351-375`) | **no** |
| Signal.evidence | left empty by the provider | empty |

The contract fields trends, events, swings, higher_side and divergences are not filled by the AMW A1 provider.

### 1b. Reused ATP modules

| Need | Module (file:line) | Gap |
|---|---|---|
| IV percentile | `option_chain/analyses.py:960` iv_rank (percentile + rank), history `analyses_routes.py:80` | none |
| IV - HV | `decision_tools/stats.py:38` hv() | no combined helper: option_fit computes ATM IV - HV |
| Skew | `analyses.py:713` iv_skew | none |
| India VIX | `context_panel/service.py:231` vix_tile | none |
| Expected move / ATM straddle | `analyses.py:603` straddle_of, `:615` expected_move; `options_builder/model.py:129` | none |
| Templates | `options_builder/catalog.py:30-71` (38 templates) | **missing**: call spread vs put, put spread vs call; ladders: only Bull Call Ladder / Bear Put Ladder (P1 checks their legs against the method) |
| Payoff, max P/L, breakevens, net Greeks | `options_builder/payoff.py:26-61`, `model.py:190, 254, 301` | none |
| N(d2) per sold strike | `model.py:134` _lognormal_cdf = N(-d2) | no named helper: add `prob_itm()` |
| Expiries + DTE | `instruments/expiry_data.py:89` (NIFTY from NSE bhavcopies), `expiry_calendar.py:44` (SENSEX Thursday from Sep 2025), holiday shift `:176`, `dte_days :224` | none |
| Broker basket margin | `get_basket_margin` (Upstox `brokers/upstox.py:623`, final_margin with hedge benefit) | none |
| Events | `conclusion/gather.py:129` (next 7 days) | no before-expiry filter: option_fit filters by the chosen expiry |
| Multi-leg executor | `execution/multileg.py:99` execute_structure (refusals, kill switch, sizing, wings first `:719`, unwind `:779`) | LIVE legs are MARKET (`:678, :701, :753`); no pacing inside (exists in `execution/ops_throttle.py`) |
| Exits | `trading/position_monitor.py:1426`; `group_meta.underlying_exits` (`db/models.py:406`, read `:1168`) | no AMW A1 invalidation / target trigger: reuse underlying_exits |
| Telegram approvals | `telegram_inbound/service.py:288-301` Approve / Reject / Snooze; nonce + HMAC `:262, :296`; whitelist `:196`; rate limit `:227`; audit `:383`; expiry `:329`; double tap `:325, :353`; re-quote `execution/approval.py:193-221` | no Details button; LIVE is web-only (`:267-284`); approved entries run PAPER only (`approval.py:313`) |
| AMW A1 Telegram message | `amw_a1/vision.py:81` enqueue, delivery `:294` | three separate photo sends (Daily, 1H, 15M), not one message |
| Conclusion panel | `conclusion/gather.py:173-200` order, `sections.py:212` OI section; frontend `terminal/ConclusionPanelV2.tsx:175` | no per-section role gate: gate by flag (owner org only) + server role check |
| Open in Options Builder | `fno/BasketPanelV2.tsx:791`, `fno/basketModel.ts:314`, panel `inplace/panels.ts:238-250` | none |
| Flags | `platform/controls.py:92` FEATURE_FLAGS, `flag_catalog.py` | a new flag must be registered there to default OFF (`controls.py:873`) |
| Static IP readiness | `compliance/static_ip.py:130`, `platform/readiness.py:224-233` | exists: P5 reuses it, nothing new |
| Language guard | `signals/language.py:242` check | none |
| AMW bot settings | `amw_bot/page.py:40` FIELDS (instrument FUTURE / OPTION, lots, expiry_rule, ...) | add instrument value "STRUCTURE"; SENSEX not in `workers/amw_a1_bot.py:61` SYMBOLS |

## 2. Provider gap (must close first, P1a)

The order derives strikes from AMW A1's targets, structure state and wave counts, but today only areas, signals (with invalidation) and drawables reach ATP.
- P1a: add optional, additive fields to the ATP contract: `Signal.plan_targets: tuple[float, ...]`, `Signal.no_opposing_zone: bool`, and `EngineResult.chart_readings` (ChartReading: trend, primary / alternate direction, invalidation, next_levels).
- The atp-private provider passes the plugin's existing values AS IS. There is no new reading and no method change. INTERFACE_VERSION stays 1, because the fields are optional and old results stay valid.
- "Target reached": ATP marks a signal done when a closed bar reaches AMW A1's own first plan target. This is a mechanical check of AMW A1's number, not a new rule (D3 below).

## 3. option_fit data contract (pure module `backend/app/option_fit/`, no database / clock / network)

```
FitInput:
  amw: {signal: {side, entry_zone, invalidation, plan_targets, no_opposing_zone, bar_end} | None,
        structure: {trend, primary_dir, alternate_dir, range_low, range_high} | None,
        areas: [{side, low, high, state}]}
  chain: {spot, expiry, dte_bucket, lot_size, strikes: [{strike, call: {ltp, iv, delta}, put: {...}}]}
  vol: {atm_iv, iv_percentile, hv, skew, vix}
  event_before_expiry: bool
  settings: {iv_high_pct (OF-Q2), credit_strike_rule (OF-Q3), hedge_width, lots, top_n,
             allowed_by_dte: {0: [...], 1: [...], 2: [...]} (empty = all fitting)}

FitResult:
  view: {direction: up|down|none, decided_by: "signal.side" | "structure.trend" | "primary/alternate conflict" | "range"}
  iv_state: {high: bool, percentile, threshold}
  structures: [{template, legs: [{expiry, strike, right, side, lots}],
                why: [lines], metrics: {net, max_profit, max_loss, breakevens, prob_itm_sold: {strike: p},
                net_greeks, margin: None (filled by the caller from the broker)}, matches: 0-3}]
  left_out: [{template, reason}]
```

- Ranking is only by how many views match (direction, IV, DTE / event). There is no hidden score.
- Lots come from his settings. option_fit adds no stop, target or R:R of its own.
- The same FitResult feeds the panel, the Telegram block and the executor legs (parity test).

## 4. Wireframes (numbers are placeholders)

Conclusion panel, section "Option structures" (below the OI reading; flag `option_fit`, owner org only):
```
Option structures                         IV 62nd pct (high) | 2 DTE | event: no
1  Bull put spread      credit ₹x/lot   max loss ₹y   BE z   P(ITM sold) 18%   3/3
2  Short put            credit ₹x/lot   max loss open BE z   P(ITM sold) 18%   2/3
[Open in Options Builder]  [Send to Telegram]
▸ Details: why-lines (direction from signal.side; sold strike at the first strike beyond
  the invalidation, distance n pts; expected move ±m vs sold strike) · left out (reason)
```
AMW A1 Telegram (ONE message: Daily / 1H / 15M album + text; sold strikes drawn on the 15M photo):
```
AMW A1 · NIFTY · buyer area reached · 15M
Option structure (top fit): Bull put spread · exp <date> · 2 DTE · IV high
Legs: SELL PE a · BUY PE b · lots n · credit ₹x · max loss ₹y · margin ₹m (broker)
[Approve] [Reject] [Snooze] [Details]        card expires in k min
```
Approve re-quotes all legs. A move beyond his slippage setting gives "price changed" with a fresh card. Fills go back to the same chat.

## 5. Phases (one branch + draft PR each; migration noted)

| Phase | Content | Migration |
|---|---|---|
| P1a | contract optional fields + atp-private provider passthrough (section 2) + "target reached" check | no |
| P1 | option_fit module, `prob_itm` helper, missing templates (call spread vs put, put spread vs call; ladder check), unit tests | no |
| P2 | Conclusion section, flag `option_fit` (OFF, owner org), Options Builder drawer | no |
| P3 | ONE AMW A1 Telegram message with the structure block; Details button; Approve -> `execute_structure` on PAPER; bot instrument "STRUCTURE"; SENSEX in bot symbols | likely yes (approval kind), checked in P3 |
| P4 | exits on AMW A1 invalidation / target via `group_meta.underlying_exits` (his switch per deployment) | no |
| P5 | LIVE path per OF-Q1 (arming + Confirm LIVE), entry legs as limit orders with his slippage, pacing via ops_throttle, static-IP readiness reused | yes (arming record) |

## 6. Tests

- option_fit, from synthetic AMW A1 results, covers:
  - each direction x IV x DTE combination;
  - no signal -> structure state;
  - primary / alternate conflict -> no direction;
  - strikes at invalidation / zone edge / target as set;
  - 0 DTE calendar exclusion;
  - the event case;
  - no look-ahead (only bars up to bar_end);
  - parity (panel = Telegram = executor legs).
- Telegram covers: expired card places nothing; double tap once; price changed; non-whitelisted chat ignored; LIVE refused unless armed (P5).
- Replay: AMW A1 on stored NIFTY and SENSEX data with chain snapshots (`option_chain/snapshots.py:352`) across 0 / 1 / 2+ DTE. One comparison page: panel, Telegram, PAPER fills; phone 390 dark + light, desktop.

## 7. Risks

1. Provider gap (section 2): without P1a there are no targets, structure state or wave counts, so debit-spread sold strikes and no-direction structures cannot be built.
2. Overlap with order 15: the vision model also returns one option trade (AP `amw_vision/output.py` OPTION_KEYS). Two option suggestions for one market can confuse (D1).
3. LIVE legs are MARKET today. Limit entries change an order path, so they wait for P5 plus his words; exits stay as they are (never blocked).
4. Telegram today runs only PAPER entries and decides LIVE on the web. OF-Q1 (b) needs a new daily arming record.
5. Stored chain snapshots for SENSEX may be thin, which limits the replay proof. The P1 replay will show the coverage.

## 8. Owner decisions (provisional defaults; also in OPEN_QUESTIONS OF-Q4..Q6)

- **D1 / OF-Q4. Direction source.** Default: as the order states, the coded AMW A1 provider (signal + reading). The order 15 vision option trade stays only in the vision report; one input adapter keeps a later switch to one setting.
- **D2 / OF-Q5. LIVE entry orders.** Default: entry legs as LIMIT at the re-quoted price ± his slippage (SEBI note in the order); unwind and exits unchanged (MARKET), so exits are never blocked.
- **D3 / OF-Q6. "Target reached".** Default: a closed bar reaching AMW A1's first plan target ends the signal for option_fit (its own number, mechanical).
- Unchanged: OF-Q1 (b), OF-Q2 percentile >= 50, OF-Q3 first strike beyond the invalidation.
