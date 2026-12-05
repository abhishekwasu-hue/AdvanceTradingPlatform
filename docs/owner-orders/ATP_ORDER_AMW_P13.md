# ATP order AMW P13 - terminal chart: AMW A1 overlay declutter + visible wave count (owner, 5 Dec; filed verbatim)

Roadmap: AMW-BOT (chart). Gate: ATP_ORDER_AMW_G0.md - no code until the owner writes APPROVED. Spec review against the code: the
section after the order.

````
# ATP terminal: prompt 13 - AMW A1 chart overlay declutter + visible wave count (aialgodesk.tech/terminal)
Overseer-only evidence (not for the code session): trade-data handover/atp_terminal/terminal_5m_*_before.jpg - NIFTY 5m, mobile:
HH / HL / LH / LL / EQH / sweep / MSS labels on every swing, 6+ zone boxes with long sentences ("Supply broken, awaiting return",
"Supply dead", "Demand dead", "Swap level (was Supply)"), labels overlapping each other and the candles, no wave count visible,
panel starts with a data warning. Companion of prompt 12 (plugin chart); same principles. Paste the block as ONE message.

```
TASK: ATP (aialgodesk.tech) terminal chart - AMW A1 overlays. Make the chart readable on any instrument, timeframe and screen:
the wave count visible, only the important highs / lows marked, no clutter. Generic rules only (no instrument- or chart-specific
tuning). Branch claude/<name>, PR, merge when CI is green; work end-to-end; open questions with a provisional default in
OPEN_QUESTIONS.md. Source of the counts: the AMW A1 provider output (same engine as the plugin, prompt 12) - the terminal only
draws it, it never computes its own swings for labels.

PART TD1 - WHAT IS DRAWN BY DEFAULT
TD1.1 Wave count: the engine's primary count on the selected timeframe - labels at its pivots for two degrees at most (larger
      structure + forming leg), bold coloured text, no background box (prompt 12 X4.6 style); invalidation and confirmation as two
      short dashed price lines; the forming leg's target zone as one translucent box right of the last bar. If the engine says
      AMBIGUOUS: both counts' names in a small chip and the deciding level as one line - not two full label sets.
TD1.2 Important highs / lows only: the swing points that define the current structure at the count's larger degree (at most the
      last 2 highs and 2 lows), each a small dot with its price; no HH / HL / LH / LL / EQH text on the chart. The structure state
      (e.g. "down: lower highs / lower lows", last BOS / CHoCH price) goes into the panel; on the chart at most the last BOS or
      CHoCH as one short line.
TD1.3 Zones: only live zones (fresh or tested, not broken / dead), at most the nearest one above and one below price; short label
      at the right edge ("S 25,780-25,820", "D 25,520-25,560"); broken / dead / swap zones hidden by default.
TD1.4 Fibonacci / time windows: only for the forming leg, only to the right of the last bar.

PART TD2 - LAYER CONTROL
TD2.1 Toolbar toggle list (persist per user): Waves ON, Key highs / lows ON, Live zones ON, Targets ON, Structure labels OFF,
      Zone history (broken / dead / swap) OFF, Sweeps OFF.
TD2.2 Turning a layer on never breaks the caps of TD3; history layers fade (lower alpha) behind the default layers.

PART TD3 - DECLUTTER ENGINE (generic)
TD3.1 Label budget by visible width: at most Policy.labels_per_100px (desktop) and a stricter mobile value (< 480 px width);
      when over budget, drop in order: zone history, sweeps, structure text, smaller-degree wave labels; the larger-degree wave
      labels and the last price are never dropped.
TD3.2 Collision avoidance on every redraw (zoom, scroll, resize): no label over another label, no label over a pivot candle
      (offset with a thin leader line if needed); text never wider than Policy.max_label_chars.
TD3.3 Zoom-aware: zoomed out -> only larger-degree labels; zoomed in -> forming-leg sub-count appears.

PART TD4 - PANEL
TD4.1 Order: status (WAIT / setup), bias, wave count (primary / alternate or AMBIGUOUS + deciding level), key levels, plans;
      data-quality notes (e.g. missing futures volume) collapsed under an info icon, never the first line.
TD4.2 Mobile: panel below the chart, chart height not reduced below Policy.min_chart_height on phones; check contrast and that
      no text is cut off (owner rule: phone layout).

TESTS (generic; synthetic data from the plugin's generator of prompt 12 T1, rendered in the terminal)
TT1 Playwright at 412 x 915 (phone) and 1366 x 768 (desktop), dark and light themes, 5m / 15m / 1h / 1D, short and long series:
    label count within budget; zero overlapping label boxes; zero labels over pivot candles; no HH / HL / LH / LL text unless the
    Structure layer is on; broken / dead zones not drawn by default; at most 2 zones and 6 horizontal lines by default.
TT2 When the engine returns a count, its larger-degree labels are on screen at the default zoom; AMBIGUOUS shows the chip and the
    deciding level only.
TT3 Toggle persistence per user; zoom in / out changes only the smaller-degree labels.
TT4 Panel order (TD4.1) and collapsed data notes.

DELIVERABLE: code + tests; before / after screenshots (phone and desktop) on synthetic series and on the live NIFTY 5m terminal of
the dev / staging build; deployment: build and deploy with the existing pipeline, then prove the live site runs the merged commit
(version / commit shown by the app or its health endpoint - read, not assumed); if the session cannot reach the server, ONE
consolidated command block for the owner (prints deployed vs merged commit, deploys only if different, background restart, health
check). Final report in Marathi, tables only.
```
````

## Spec review against the code (5 Dec; no code written - gate G0)

| Item | What the code has today (file) | Gap to build |
|---|---|---|
| TD1.1 two degrees, AMBIGUOUS chip, deciding level, target box | Drawable has concept / kind / label / style only, no degree or role (backend/app/engine_provider/contract.py); the plugin's overlay items carry no degree either (atp_private _child ITEM_KEYS); the engine's top-down result has largest / following / forming structures, ambiguity and the deciding level, but the provider does not pass them | Optional provider output "chart_reading" (count roles, pivots + labels per degree, invalidation, confirmation, target zone, AMBIGUOUS + deciding level) in the contract + the provider; the terminal only draws it |
| TD1.2 key highs / lows at the larger degree, structure state | Market-structure labels on every swing (352 HH / HL / LH / LL on NIFTY 5m, review_round1); no "larger degree" swings in the output | The provider gives the last 2 highs / 2 lows of the larger degree and the structure state; the terminal draws dots with prices |
| TD1.3 live zones only, nearest above / below, short label right edge | Zone state only inside the label text ("Supply dead", "Swap level (was Demand)") | A zone state field (fresh / tested / broken / dead / swap) in the output; selection and label in the terminal |
| TD1.4 forming-leg levels right of the last bar | Fib levels of the primary and the alternate, from the leg start | Role "forming leg" from the provider; the terminal clips to the right of the last bar |
| TD2 toggles persisted per user | 9 toggles, useState only (frontend/src/chart/ChartsPageV2.tsx:243, amwLayer.tsx:46-53) | The TD2.1 list, saved in the user's chart prefs (/me/prefs/chart) |
| TD3 budget, collisions, zoom-aware | Only "level labels too close" are dropped (amwLayer.tsx amwLayerData); no budget, no collision check, no zoom awareness | Declutter in the chart layer on every redraw; the Policy values as ATP settings |
| TD4 panel order, collapsed data notes | The AMW bar shows status / counts / the gaps note in the open (amwLayer.tsx AmwBar) | Panel rows from the provider's reading; notes behind an info icon |
| Deploy proof | Health prints the engine name + version and ATP_PRIVATE_VERSION (12-char sha) | Owner block prints merged vs deployed commit |
