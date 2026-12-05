# ATP order OPT-FIT v2 (owner, 5 Dec) - option structures linked to the AMW A1 bot + Telegram approval

Filed verbatim from the owner's message. Supersedes OPT-FIT v1 completely (v1 has no file in this repository).
Owner line at the end (Marathi, transliterated): "baakiche kaam purna jhalyanantarach ya promptnusar pudhil kaam suru kara."
("start the work by this prompt only after the remaining work is finished"). Roadmap: OPT-FIT. Phase 0 = plan only; no
code until the owner writes APPROVED.

```
ORDER OPT-FIT v2 (supersedes OPT-FIT v1 completely): option-structure logic linked to the AMW A1 bot + Telegram approval (owner order, for his own trading)

Owner words (append verbatim to docs/owner-orders/INBOX.md with this order): the AMW A1 bot already studies the full market structure; option strategies must be built to match it; no separate technical analysis - only the option logic and the strategy logic, linked to AMW A1.
Rules re-read first (CLAUDE.md, ROADMAP). DECISIONS + roadmap ID + README line in a small docs PR. PHASE 0 is a plan only: no code until the owner writes APPROVED.

1. GOAL
When the AMW A1 bot (AMW-BOT, app/amw_a1 + app/amw_bot, engine in atp-private) reads a setup on a closed bar, ATP turns that reading into the option structures that fit it, with strikes placed on AMW A1's own levels, the implied-volatility state and the days to expiry; shows them with a plain explanation in the Terminal Conclusion panel (next to the OI reading) and on the AMW A1 Telegram message; the owner's Approve tap places the chosen structure through the existing multi-leg executor in his mode (PAPER or LIVE). Exits follow his exit settings and AMW A1's own invalidation (position monitor). Underlyings: NIFTY (NSE weekly) and SENSEX (BSE weekly) - add SENSEX to the AMW A1 bot symbols; any other symbol by his choice. Target: about 90 % automation, the entry trigger in his hand.

2. NO NEW TECHNICAL ANALYSIS
Direction, areas, invalidation and targets come ONLY from the AMW A1 provider output (EngineResult: Signal with side, entry_zone, invalidation = structural stop, evidence; areas / zones with state; structure events; wave counts primary / alternate with invalidation; trade plan targets = opposing-zone edges). Do not add any chart reading, indicator, OI-based direction or level of your own. Option-chain data is used only for option pricing facts: IV, expected move, Greeks, premiums, margin.

3. OPTION METHOD (research finding - source: Colin Bennett, "Trading Volatility"; study notes: trade-data research/books/notes/notes_Bennett_TradingVolatility_Sadowski_9Strategies.md, Parts 1 and 3)
- Index implied volatility is on average priced above the volatility later realised (the option seller's edge, larger for indices). A short-premium position is implicitly long the market and loses most in sharp falls.
- Structure = direction view x implied-volatility state:
  up + IV high: short put, bull put spread, call spread vs put, bullish risk reversal, put ratio spread / ladder;
  up + IV low: long call, bull call spread;
  down + IV high: short call, bear call spread, put spread vs call, bearish risk reversal, call ratio spread / ladder;
  down + IV low: long put, bear put spread;
  no direction (range) + IV high: short straddle / strangle, iron condor, iron butterfly, butterfly;
  no direction + IV low: long straddle / strangle.
  Structures selling two options per one bought suit high IV.
- Strikes: a sold option's strike sits at a level expected to hold (support for puts, resistance for calls); a bought-spread's sold strike sits at the target level; a hedge strike by the user's width.
- Expiry: short premium should expire before a known high-volatility event; long premium after it. The nearest expiry has the highest theta and the highest gamma.
- Explanation rules of thumb: expected move = spot x IV x sqrt(T) (and the ATM straddle); delta is not the probability of finishing in the money - use N(d2).
- India facts (verified): NIFTY weekly every Tuesday, SENSEX weekly every Thursday, holiday -> previous trading day. On expiry day the expiring contract gets no calendar-spread margin benefit and short options expiring that day carry an additional extreme-loss margin: show the broker's margin for the exact basket, never an estimate.

4. MAPPING AMW A1 -> OPTION STRUCTURE (pure module app/option_fit/, no database / clock / network)
- Direction view: the side of the active AMW A1 signal (SETUP_CONFIRMED, not invalidated, target not reached). With no active signal: the AMW A1 market-structure state it reports (up / down / range); when primary and alternate wave counts point in opposite directions, or the structure is range, the view is "no direction". The module states which AMW A1 field decided the view.
- Strike levels from AMW A1 only:
  credit structures: the sold strike beyond AMW A1's invalidation (structural stop) / the buyer-zone edge for puts, the seller-zone edge for calls - the user chooses: at the invalidation, at the zone edge, or the first listed strike beyond it;
  debit spreads: the bought strike near the entry zone, the sold strike at AMW A1's target (opposing-zone edge); with no opposing zone, the plan's own no-target rule as AMW A1 reports it;
  no-direction structures: sold strikes at the edges of the range AMW A1 reports.
- IV state: ATM IV percentile (option_chain/analyses.py iv_rank) vs the user's threshold; also IV - HV, skew, India VIX shown as facts.
- Days to expiry: each underlying's own calendar (app/instruments/expiry_calendar.py, expiry_data.py); buckets 0 DTE, 1 DTE, 2+ DTE; per bucket the user selects which structures may be suggested (nothing pre-selected; empty = all fitting). On 0 DTE a calendar needing the expiring contract is not offered (margin reason). Show theta per day and gamma for the expiry.
- Event before expiry: from the events read the Conclusion panel already uses.
- Output per structure: legs (expiry, strike, side, lots from his settings), why-lines (which AMW A1 field gave the direction, which AMW A1 level each sold strike sits on and its distance from spot, IV state with number, DTE theta / gamma note, event yes / no, expected move vs sold strikes), metrics (credit / debit, max profit, max loss, breakevens, N(d2) probability per sold strike, net Greeks, broker margin), and the structures left out with the reason (Details). Ranking only by how many views match (direction, IV, DTE / event); no hidden score.
- Payoffs, Greeks, templates: app/options_builder (add catalog templates the method needs that are missing, e.g. call spread vs put / put spread vs call - check first).

5. WHERE IT SHOWS AND HOW IT FIRES
- Conclusion panel: section "Option structures" under the OI reading, numbers first, top N (setting), why-lines and left-out list behind Details, buttons "Open in Options Builder" (drawer, in place) and "Send to Telegram". Flag option_fit, owner / admin only, OFF by default. Text passes signals.language checks.
- Trigger: every new AMW A1 signal on a closed bar (same engine_runner tick, same dedupe) computes option_fit and adds the structure block to the SAME AMW A1 Telegram message (the Daily / 1H / 15M Vision charts, AMW-BOT-Q15) - one message, not two - with the sold strikes drawn on the chart photo. No separate watcher.
- AMW A1 deployment setting "Entry instrument": underlying-as-today or "option structure" (top fit or a fixed structure he picks). Only one entry per signal.
- Card buttons: Approve, Reject, Snooze, Details. Card expiry = setting; expired = nothing placed. Approve re-quotes all legs; if the net premium moved beyond his slippage setting, answer "price changed" with a fresh card.
- Approve -> app/execution/multileg.py (entry refusals, kill switch, his risk checks only if he turned them on, sizing from his settings, wings first on LIVE, unwind on partial failure). Fill message back to the same chat.
- Exits: his exit settings via the position monitor, plus AMW A1 invalidation / target as exit triggers when he turns them on for the deployment. Telegram "Exit now?" with confirm as today. Exits are never blocked.
- Telegram security as today: one-time nonce + HMAC, chat whitelist, rate limit, audit row per approval (who, chat, mode, legs, quotes).
- LIVE over Telegram: per OF-Q1 below. LIVE stays OFF until the owner's own words.
- SEBI retail algo framework (in force): API orders only from the whitelisted static IP of the registered broker app; under 10 orders per second per exchange (pace leg placement); limit orders with his slippage setting (brokers may convert market orders to market-price-protection). Add a read-only readiness check: server outbound IP vs IP registered with his broker app.

6. TESTS AND PROOF
- option_fit unit tests from synthetic AMW A1 results: each direction x IV x DTE combination; no active signal -> structure state; primary / alternate conflict -> no direction; strike placement at invalidation / zone edge / target as set; 0 DTE calendar exclusion; event case; parity (panel = Telegram block = executor legs); no look-ahead.
- Telegram: expired card places nothing; double tap once; price-changed path; non-whitelisted chat ignored; LIVE per OF-Q1.
- Replay: AMW A1 replay on stored NIFTY and SENSEX data with chain snapshots across 0 / 1 / 2+ DTE: one comparison page (panel section, Telegram message, PAPER fills; phone 390 dark + light, desktop).

7. OWNER DECISIONS (OPEN_QUESTIONS with provisional defaults; continue on the defaults)
- OF-Q1 LIVE approval from Telegram: (a) web + authenticator only; (b) DEFAULT: Telegram Approve for LIVE only after he arms "LIVE approvals from Telegram" once per trading day on the web with his authenticator code, plus a second "Confirm LIVE" tap; (c) Telegram Approve alone. PAPER: Approve alone.
- OF-Q2 IV high / low: DEFAULT ATM IV percentile >= 50 = high (setting).
- OF-Q3 Credit strike placement: DEFAULT first listed strike beyond AMW A1's invalidation; hedge width = his Options Builder setting.

8. PHASES (one claude/<name> branch + draft PR each; Marathi reports <= 25 lines; migration yes / no)
P0 plan (AMW A1 output fields used, with file / line; reused modules; option_fit data contract; panel + Telegram wireframes; tests; risks) -> APPROVED. P1 option_fit + catalog additions + tests. P2 Conclusion section (flag option_fit). P3 AMW A1 Telegram block + Approve -> multileg on PAPER + SENSEX in bot symbols. P4 exits on AMW A1 invalidation / target (his switch). P5 LIVE path per OF-Q1 + static-IP readiness check.
```
