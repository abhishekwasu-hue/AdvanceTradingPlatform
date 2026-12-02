# BOT-VISION: a Vision button on each bot (plan, owner 2 Dec)

Owner (2 Dec, Terminal "Bots & signals" screenshot): a Vision button on the bot. Click: the chosen bot's logic is
drawn on the chart, the chart goes to the AI, and the AI's fully annotated chart plus the trade plan come on
Telegram. "Make the plan first." Status: PLAN ONLY, nothing built until the owner says go.

## What exists today (audited)

| Piece | Where | Reused for |
|---|---|---|
| Vision on the user's own AI key: server-rendered chart (ATP's bars + levels) -> one provider call -> parsed judgements (Zones, Structure, Pullback & trigger, Entry / SL / Target as ✅ / ⚠️ / ❌) -> in-app report + Telegram photo. Numbers only from the engine; an instructing note is withheld. Subjects today: proposal, scan alert, daily review | `backend/app/ai/vision_audit.py` (flags `vision_byok`, `vision_byok_v3`) | Steps 3-5: one new subject `on_demand` |
| SRV2 bot ("My trading agent"): Trade's own Vision card (chart + ✅ / ✏️ / ❌) to his Telegram; a test card exists | atp-private srv2 runner, `app/srv2bot/test_card.py` | The SRV2 bot's drawing and its plan |
| The bot's logic as chart marks: engine annotations (areas, structure, pullback, trigger, divergence) | `app/charts/workspace_reading.py` (`engine_annotations`, `atp_annotations`) | Step 1 for engine / template bots |
| AMW A1 drawing (count, sub-waves, invalidation / confirmation, zones, status panel) | atp-private plugin `ew_overlay.wave_items` (v0.10.0) | Step 1 for the AMW bot (AMW-BOT phase 6) |
| Telegram photo send | `ai/vision_audit.send_photo`, `telegram_inbound/service.send_photo` | Step 5 |
| Bots & signals panel (read only) | `frontend/src/terminal/PanelsV2.tsx` | The button |

## The flow

1. **Button.** Each bot row in "Bots & signals" (Terminal) gets a `Vision` button (an icon plus the word). The button
   only reads: it never places, blocks or changes an order (ADR-0006).
2. **Draw on the chart (instant, no AI).** `GET /api/bots/{id}/drawables?symbol&tf` returns the bot's own logic as
   chart marks from the bot's engine on closed bars only:
   - SRV2 / engine bots: their areas, structure, pullback, trigger level and invalidation;
   - AMW bot: the wave count with sub-waves, zones and invalidation / confirmation;
   - template bots: only the indicators and levels the strategy uses.
   The Terminal chart turns on a "Bot view" layer with these marks. The Chart panel shows a chip
   "Bot view: <bot name>" with a close (x) button.
3. **Send to the AI.** `POST /api/bots/{id}/vision` queues one `vision_reports` row (subject `on_demand`, his own bot
   only). It uses the same queue as today: one click is one call, with a per-user cap per hour. The worker renders
   the SAME marks on a server chart: a deterministic PNG from ATP's own bars, no browser screenshot, no look-ahead.
   That chart goes to the provider the user chose, on HIS key (BYOK), with a minimal context (symbol, timeframe,
   the bot's kind, the marks as a numbered list).
4. **AI annotation.** The AI answers in a fixed JSON shape:
   - a verdict per mark (✅ agrees / ⚠️ unsure / ❌ disagrees) with a short note;
   - its own reading in structure words (trend, area, pullback pattern, commitment);
   - up to N extra marks, each tied to an existing bar and to a price that is already on the chart.
   The server draws those onto the PNG, so the result is the "AI-annotated chart". The AI never invents a number: as
   today, digits in its notes are dropped and the levels come from the engine.
5. **Trade plan.** The plan is the bot's OWN plan from HIS settings (entry trigger, stop level, target levels, lots,
   R:R from his dashboard; nothing added). The AI only marks each part ✅ / ⚠️ / ❌. If the bot has no setup now, the
   plan line reads "No setup now: reading only".
6. **Telegram + app.** He receives one photo (the AI-annotated chart) and a caption of at most 1024 characters with
   PRIMARY reading, the plan with its ✅ / ⚠️ / ❌, and invalidation. No ✅ / ❌ order buttons: this is a view, not a
   card. The same report is in the app (Vision reports). The chip shows "Sending... / Sent to Telegram ✓ /
   Skipped: <reason>". Possible reasons: no AI key, no Telegram link, cap reached, market data missing.

## Safety and policy

- PAPER and LIVE alike: the button reads only. Orders keep their own path; Vision never approves or places anything.
- His own bot and his own symbol only (server checks owner + `require_role`); the key and the chat are his.
- Text in structure words. The plan numbers are his bot's settings, shown the way today's Vision report shows a
  proposal's levels (see Q2).
- Flag `bot_vision_button` (default OFF, the owner turns it on), behind `ui_v2`.

## Phases (one PR each)

| # | What | Tests / proof |
|---|---|---|
| V1 | `GET /drawables` per bot kind (SRV2 engine, templates; AMW after AMW-BOT phase 3) | unit: closed bars only, his bot only, tenancy route table |
| V2 | "Bot view" layer + Vision button in the panel | vitest + Playwright, desktop / phone, light / dark screenshots |
| V3 | `on_demand` subject in `vision_audit`: render the marks, call, parse the AI marks, draw them | parser tests (no digits, no instruction), cap, skip reasons |
| V4 | Telegram photo + caption, in-app report, chip states | fake Telegram, caption length, sanitised errors |
| V5 | Owner check on the real site with one bot, then flag decision | his screenshot ✅ |

## Open questions (provisional defaults; also in OPEN_QUESTIONS.md, BOT-VISION-Q1..Q3)

1. Q1 AI cost: on his own AI key only (BYOK, like today's Vision)? Default: yes. Without a key, the chart and the plan
   still go to Telegram without the AI notes.
2. Q2 Plan numbers: the bot's own settings (entry trigger, stop, targets, lots), shown as today's Vision report does
   for a proposal, with the AI only judging ✅ / ⚠️ / ❌. Default: yes. The AI never proposes its own levels.
3. Q3 When there is no setup: allow the button anyway (a reading of the current chart), or only when the bot has an
   area / setup? Default: allow always; the plan line reads "No setup now: reading only".
