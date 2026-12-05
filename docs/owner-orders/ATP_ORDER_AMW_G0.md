# ATP order AMW G0 - chart gate before prompts 12 / 13 (owner, 5 Dec; filed verbatim)

Roadmap: AMW-BOT (chart). Status: G0.1-G0.4 delivered (private trade-data research/amw_a1/review_round1/); WAITING for the
owner's written APPROVED before any prompt 12 / 13 chart code.

```
STOP before coding prompts 12 (plugin chart) and 13 (terminal chart). First show, then build after written APPROVED.

WHY THE CHART EXISTS (read this first; every drawing must serve it)
The chart is for ONE thing: a trading decision by an options seller who trades pullbacks only (trend -> buyer / seller area ->
correction pattern showing weakening momentum -> commitment candle). A trader must get these six answers from the chart in about
five seconds, without reading the panel:
  Q1 Trend at the larger degree (up / down / unclear).
  Q2 Where we are in the wave count (which wave / leg is forming now).
  Q3 The area where a trade would be taken (the buyer or seller zone ahead), or "no area".
  Q4 What must happen there before acting (the trigger), or "WAIT: <missing step>".
  Q5 Where the idea is wrong (invalidation level).
  Q6 Where it is going (target zone of the next leg).
Anything on the chart that does not help Q1-Q6 is noise and must not be drawn by default. Drawing every swing, every dead zone or
every label is not analysis.

G0.1 CURRENT STATE: produce screenshots of what the plugin chart and the terminal chart show today (no code change):
     terminal on phone (412 x 915) and desktop (1366 x 768) for NIFTY 5m, 15m, 1h and 1D, BANKNIFTY 15m, and one other instrument;
     plugin one-chart output on two synthetic series (prompt 12 T1 generator if present, else any series). For each screenshot
     fill a table: Q1-Q6 -> answered from the chart alone? (yes / no / wrong) + what on the chart is noise.
G0.2 UNDERSTANDING: write in plain words (half a page) what you think the trader decides from this chart and why each default
     layer exists; list what you will remove and why.
G0.3 PROPOSAL: render the proposed design from real engine output (not hand-drawn), same instruments and screens as G0.1, and the
     same Q1-Q6 table for each, plus the list of default layers, label caps and colours.
G0.4 Push all screenshots and tables to the private repo trade-data research/amw_a1/review_round1/ (never to the public repos) and
     report the paths. Then WAIT. Do not implement prompts 12 / 13 until the owner writes APPROVED (with any changes he asks).
G0.5 After approval, every later PR that changes a chart must include before / after screenshots (phone + desktop) and the
     Q1-Q6 table; a chart that cannot answer Q1-Q6 is not done.

Report in Marathi, tables only.
```
