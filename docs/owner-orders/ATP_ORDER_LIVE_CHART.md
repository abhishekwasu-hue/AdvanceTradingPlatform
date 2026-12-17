# ATP_ORDER_LIVE_CHART - Terminal chart stuck on "Loading prices..."; live like a broker chart; stale Vision plan chip (owner, 14 Dec)

Roadmap: LIVE-CHART. Status lives only in docs/ROADMAP.md.

## Order text (verbatim)

OWNER REPORT (14 Dec, market hours, desktop): Terminal > Chart NIFTY 50, 15m - stuck on "Loading prices..." (no candles).
Owner order: fix it, and make the chart live like the broker's chart.
Also on the same screen: "Vision plan - Broken - 10 Dec, 08:20 IST" on 14 Dec (no newer plan after the weekend).

Code read (ATP main): MultiChartV2 Cell shows "Loading prices..." while `waiting` = no timeframe yet, or candles loading,
or (not running AND no candles); running = useOnScreen(cell) && page visible. So it hangs if the candle call never answers
/ errors without an empty-state, or if the cell is judged off-screen inside the Terminal's docked panel layout. Live
updates: per-tick push only with the flag `live_push` (needs a broker live stream); else LTP polling timers.

STEP 0 - find the cause on the LIVE site (owner's account, desktop and phone), no guessing:
 the candle request(s) for that cell: URL, status, time, body (409 Tier C? empty? error?), console errors; whether the
 cell's on-screen observer reports it visible inside the Terminal dock; the broker data state for the owner (Upstox daily
 login / analytics token, live stream connected, ticks arriving for NIFTY 50); `live_push` live state for his organisation;
 the vision worker: why no FULL read on 11-14 Dec (worker running? 08:00 job? errors?). Report each with evidence, then fix.

BUILD:
1. The chart never waits silently: after a short timeout the cell shows the actual reason in plain words (no broker
   session / data delayed / request failed - Retry) instead of "Loading prices..." forever.
2. Live like a broker chart (while the market is open, chart visible): every tick updates the forming candle (close,
   high, low, volume) at once; a new candle opens exactly on the timeframe boundary (IST); no reload / flicker / scroll jump;
   the last-price line and the price-scale label move with the tick; a small "Live" / "Delayed Ns" chip from the age of
   the last tick. With no stream: the fastest polling the data source allows, labelled "Delayed".
3. Same behaviour on the Terminal chart, Charts page and phone; the docked-panel on-screen check works (a visible panel is
   never paused).
4. Vision plan: if the daily read did not run, the chart's plan chip says "No plan today - last <date>" (not an old
   "Broken"); fix the cause found in Step 0.
Tests: forming-candle update from ticks; boundary roll-over; stale stream -> Delayed chip; candle error -> reason shown;
docked panel visible -> running. Proof: a short screen recording (GIF) of the live 5m chart updating tick by tick, plus
phone + desktop screenshots.

## Notes (Claude)
- Claude cannot log in to the live site as the owner. Step 0 evidence comes from (a) the code, (b) one read-only server
  command the owner runs (flags, broker session, stream and ticks, request log, vision worker log), (c) the owner's
  browser if needed. Build items 1-3 do not depend on the Step 0 cause and start at once; item 4's cause needs (b).
