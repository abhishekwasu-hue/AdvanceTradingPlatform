# VISION LIVE - the AMW vision analyst on the owner's Telegram (flag `amw_vision`, owner only)

Owner order: trade-data `handover/amw_ew/ATP_PRIORITY_vision_live_first.md`. Code: `backend/app/amw_vision/live.py`
(worker loop, reads), `watcher.py` (events, code only), `live_store.py` (plan / caps / queue / buttons), `inbound.py`
(Telegram buttons and replies). Information only: no order is placed, blocked or changed; PAPER untouched.

**Migration: no** (all state is JSON rows in `runtime_counters`, name `amw_vision_live`).

## What it does

| When | What |
|---|---|
| Once every trading day at 08:00 IST, before the FULL read (owner addendum 5; code, no AI) | Skip check on the current plan: (1) not BROKEN; (2) the previous NIFTY close and the GIFT implied open both inside the plan's levels (no plan level, zone distal line or drawn line at its value now between the plan's reference price and either; GIFT missing: the close alone); (3) T1 not reached; (4) no plan's bar window passed (`plans[].bar_window`, the read's own bar numbers on the named timeframe, counted against the stored drawing); (5) age in sessions, today's included, <= `plan_max_age` (default 3); (6) not the first session after an expiry of a trade instrument (`full_after_expiry`, default on). All true -> no FULL read, one line "FULL skipped - price inside the plan (age n/max). Watching triggers." with [Re-read now]; watcher and CHECK reads go on with that plan. Any false -> "FULL read runs - <the condition>." and the FULL read as usual |
| Any time something is missing (owner 9 Dec: the system never stops) | One Telegram line, once a day per kind, and the work goes on: no broker session (the plan is not watched until the login; retried every minute), no NIFTY 1-minute bars, no GIFT at the close, GIFT missing at 08:00 (said in the 08:00 line; the check uses the close alone), a read that crashed (the plan and the watcher go on; Re-read now), a watcher step that failed (retried every minute) |
| Refined entry zone (REZ; owner addendum 6, prompt v2.3) | The read picks one fresh 5m / 15m zone inside each plan area, drawn as "REZ <proximal>-<distal>" on the Telegram charts and the terminal layer. The watcher's entry event (a) is the price touching a REZ proximal line (the plan area when the read found none, "REZ none") -> a CHECK read. A closed 5m bar beyond a REZ distal line is a break: one note, the plan stays (as every zone break); a gap beyond it is a gap break. The 08:00 skip check counts the REZ distal line, and a zone / REZ / line the watcher saw crossed makes the FULL read run. The 5m image starts a few bars before the plan area / REZ base (`zoom_5m`, default on). A correction sent with a chart is kept in the corrections history as the owner's chart example - a reference, never a rule; the newest 3 charts go with every read |
| A break (owner: confirmed breaks; supersedes VL-Q21) | Plan invalidation / deciding level: a closed 15m bar beyond (or a gap beyond) -> the plan is BROKEN and a break FULL read is queued at once ("BREAK: ... - re-reading"). A drawn zone, REZ or wave line: one closed bar of its own timeframe beyond (REZ 5m, zone / line 15m; a gap is judged by the first bar's close) -> "BREAK? <item> <price> - waiting for confirmation", no read; the next `break_confirm_bars` (default 1) closed bars also beyond -> "BREAK confirmed: <item> - re-reading" and a break FULL read at `effort_break` (medium); a close back inside first -> "False break: <item> - checking trigger", the item stays valid and a CHECK read runs. Break FULL reads: `break_cap` 3 a day, then a note with [Vision]; only the newest waits in the queue; each shows its time and cost |
| Addendum 7: LOCAL read | A CONFIRMED break of a zone, REZ, wave line or the 15m-degree plan invalidation / deciding level -> a LOCAL read (15m + 5m charts and tables; the plan's daily and 1h reading as text; `effort_break`, medium). Its answer becomes the plan (NOT REVIEWED); the daily / 1h levels and drawing of the old plan stay. "FULL read needed" in the answer -> a FULL break read. The plan void (daily-degree invalidation: a closed 15m bar or a gap beyond) -> an immediate FULL read. Break FULL + LOCAL reads share `break_cap` (3 a day) |
| Addendum 7: entry watch | Code only, no AI: on each closed 5m bar inside a REZ (else the plan area), the plan side's Nison patterns (buy: hammer, bullish engulfing, piercing, morning (doji) star, tweezer bottom; sell: shooting star, bearish engulfing, dark cloud cover, evening (doji) star, tweezer top) -> "Pattern: <name> on the 5m bar HH:MM ... - checking trigger" and a CHECK read with the event (one per bar; only the latest closed bar). A REZ touch alone -> one line "Price in REZ - watching 5m candles". A false break and a pattern on the same tick -> one CHECK carrying both. Thresholds: vision setting `patterns` (shadow_ratio 2, small_body_pct 35, opposite_shadow_pct 10, long_body_pct 60, doji_pct 10, pierce_pct 50, star_close_pct 50, tweezer_pct 0.02, trend_bars 3). CHECK cap 4 a day. The weekly report shows LOCAL reads and per pattern the CHECK answers |
| Auto-trade (owner order, PAPER first, owner answers) | A CHECK read answering TRADE_NOW places ONE hedged net-credit trade, no tap. The plan is read from NIFTY; the code chooses ONE instrument + expiry by the real exchange expiry dates and `vision.auto.expiry_cutoff` (14:00 IST): before the NIFTY weekly expiry day's cut-off -> NIFTY current weekly; then until the SENSEX expiry day's cut-off -> SENSEX current weekly (levels by the NIFTY / SENSEX LTP ratio, strikes from the SENSEX chain); then -> NIFTY next weekly. The CHECK read gets only that chain. **Vision mode** `vision.auto.mode` PAPER / LIVE, default PAPER, independent of the account LIVE switch. Approval-only / "Ask me first" does not apply to the vision path (PAPER = automatic; LIVE = only on an APPROVED plan; LIVE vision orders not built yet -> refused). Refusals (one Telegram line, nothing placed): no TRADE_NOW option for the chosen expiry, not a hedged net credit, the answer's own calc mismatch, option_fit method mismatch on the live chain, credit slippage over `vision.auto.credit_slippage_pct` (20), event before expiry, a vision position already open (ONE in total), another read waiting / running, the plan changed, kill switch / risk caps. Lots: the owner's vision setting. Exits: plan SL / T1 on the underlying. Timing: each entry logs pattern bar close -> CHECK answer -> fill (weekly report: averages). `vision.auto.on` false stops new entries |
| Auto-trade exits, pause, daily line, track record (next PR) | Plan void (AT-Q7) -> "EXIT vision trade (<why>): CLOSED, P&L ±x" on Telegram (setting `vision.auto.exit_on_void`, default ON; LIVE in Phase 0: the line says FAILED, the position monitor keeps its exits). Every ENTRY line carries [⏸ Pause bot] = the vision strategy's kill switch (no new vision entry; open positions keep their exits; resume in the web app, Kill switch). The daily cost line adds "Vision trades today (MODE): n entered · closed P&L ±x · k open". Every closed vision trade goes into the track record (key auto:<group>, outcome WIN / LOSS / FLAT, option P&L, exit reason) - the real result, PAPER or LIVE |
| After the week's last session | One Telegram report: FULL reads run / skipped, REVISE, CHECK, cost and average time by type |
| Once every trading day at 08:00 IST (`full_at`; owner addendum 4, replaces the read after the close) | FULL read with GIFT Nifty (last price, its price at the previous NIFTY close = a snapshot taken at 15:30-16:00 IST, implied gap and open; "GIFT not available" when a piece is missing; source: the TODAY-GIFT Upstox quote; owner "A and C": the read uses the 15:30 snapshot, and the quote's own "previous close" is stored beside it at 15:30 and 08:00 as `giftcheck:<day>` + the log line "vision live GIFT check" to find which session that close is) and an "Exp. open ~<price>" tag on the charts (NIFTY; 1D / 1h / 15m / 5m, no chain) -> message 1 = the chart album (one line under each chart: decision · area · SL · T1); message 2 = the Marathi card (<= 10 lines) + one short mode / plan / cost line + [Details] [Approve plan] [Correct] (owner fix 1, prompt v2.2: option trades only hedged net-credit structures; fresh demand / supply zones and book wave lines only inside the relevance range); then one line with the day's total cost |
| Market hours, every minute | Watcher on the current plan (approved or not reviewed): a / c -> CHECK read (the entry); a BREAK (b / d / z / l) -> one note "BREAK: <item> at <price>." with [Vision], and NO read (owner 9 Dec: one FULL read a day - the direction comes from it, the reads after it are for the entry). b / d also mark the plan BROKEN ("The next FULL read runs at 08:00 IST."); z / l: the plan stays, that zone / line is no longer watched |
| [Details] | The plan's details tables (readings, time, what the chart does not show) |
| [Approve plan] | Plan APPROVED (optional - without it the plan runs as NOT REVIEWED) |
| [Correct] | The next text or photo (caption optional) within 30 min = the correction -> REVISE read; voice -> "Voice is not set up yet" |
| [Re-read now] | FULL read |
| [Vision] or `/vision` | CHECK read (event e) |
| Every read | Daily caps checked first (FULL 1, REVISE 3, CHECK 4; button reads count; ON by default, owner 9 Dec); every message shows its cost; the own-key spend cap never stops a vision read (the caps are the limit; spend is metered) |

Events: a = the price enters a plan area; b = a closed 15m bar beyond the invalidation / deciding level; c = the first
projection reached; d = the open gaps beyond a plan level, a drawn zone's distal line or a drawn line; z = a closed 15m bar
beyond a drawn zone's distal line; l = a closed 15m bar beyond a drawn wave line (its value moves by its slope per bar of its
own timeframe). Each once per plan and item. Relevance range (drawing only): last price +/- the larger of (10-day average
daily range x `relevance_multiplier`, default 1) and (`relevance_pct` % of price, default 2 - owner) - zones / lines outside it are
not drawn and not watched. Settings live in the AMW A1 runner settings under `vision` (no page yet).
The first 3 days with messages are labelled "VISION LIVE TEST".

## Needs (already in place for the vision proof)

- The private package (`ATP_PRIVATE_REF`, deploy key `~/.ssh/atp_private_ro`) - runbook 4d.
- The private data read-only key and `ATP_TRADE_DATA_REPO` (as `atp.sh vision-proof`): the deploy copies its
  `amw_vision` folder to `/opt/atp/amw-vision`, mounted read-only into the backend and the worker as `AMW_VISION_DIR`.
- Settings -> AI: the owner's Anthropic key. Upstox connected (ATP's own app) for prices, bars and chains.
- Settings -> Alerts -> Telegram: the bot with the owner's own chat; Telegram inbound on (flag `telegram_inbound`) and its
  webhook registered, so the buttons reach ATP.

## The owner's ONE block (replace `<REF>` with the atp-private merge commit sha)

```sh
su - atp -c "cd /opt/atp && (grep -q '^ATP_PRIVATE_REF=' .env && sed -i 's/^ATP_PRIVATE_REF=.*/ATP_PRIVATE_REF=<REF>/' .env || echo 'ATP_PRIVATE_REF=<REF>' >> .env) && nohup sh -c '/opt/atp/deploy/atp.sh deploy && /opt/atp/deploy/atp.sh health' > /tmp/atp-deploy.log 2>&1 &"
```

Then, when it has finished: `tail -n 15 /tmp/atp-deploy.log` (look for `vision prompts copied to /opt/atp/amw-vision`).

After the deploy, in the app (the script never changes a flag): Admin -> Controls -> `amw_vision`: keep "everyone" OFF
and add ONLY your own organisation. Telegram goes only to your own chat. To stop: remove your organisation again.

Settings (optional; defaults shown), in the AMW A1 runner settings' `vision` block: `caps_on` true (owner 9 Dec, fix 1:
caps ON by default; `false` turns them off - reads are then counted and shown as N/∞), `caps` {full 1, revise 3, check 4},
`typical_move` "100-200", `zoom_5m` true (addendum 6), `break_confirm_bars` 1, `break_cap` 3, `effort_break` medium, `effort_check` (empty = the package default), `correct_window_minutes` 30, `horizon_sessions` 2.
