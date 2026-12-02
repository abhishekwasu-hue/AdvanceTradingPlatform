# BOT-VISION: a Vision button on each bot (plan, owner 2 Dec)

Owner (2 Dec, Terminal "Bots & signals" screenshot): a Vision button on the bot. Click: the chosen bot's logic is
drawn on the chart, the chart goes to the AI, and the AI's fully annotated chart plus the trade plan come on
Telegram. "Make the plan first." Status: APPROVED 2 Dec ("Go ahead") with the defaults Q1-Q5; building V1.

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

## AI responsibilities (owner 2 Dec: "we pay for the AI key, so give the AI responsibility")

The AI does real work and is measured on it. Each item says what the AI owns, what stops it from inventing anything,
and how its work is checked.

| # | The AI owns | Guard | Measured by |
|---|---|---|---|
| R1 | **Independent second reading.** It reads the plain chart FIRST, before it sees the bot's marks, and gives its own reading: trend, buyer / seller area, correction pattern, commitment candle (his method's order). Only then does it compare that with the bot: agree / partly / disagree, and why. | Areas must snap to real swings on the chart (the server keeps an area only if its edges fall on bar highs / lows within the tolerance); everything else is structure words. | Agreement rate with the bot; when they disagree, which one the market proved right (R6). |
| R2 | **Scenarios.** For every reading: a primary and an alternate scenario, each with the structural level that would cancel it. | Each level is taken from the chart's own swings (snapped), never a round number. | How often the stated cancel level was the one that decided. |
| R3 | **The plan narrative.** It writes the trade plan in words from HIS settings. The AI does not set the numbers; it says which scenario they belong to, what must happen first (visit, closed break, retest) and what would invalidate the plan. | Entry / stop / target / lots come only from the bot's settings (CLAUDE.md 3). | Owner's ✅ / ❌ on the Telegram message (one tap; stored). |
| R4 | **Watchman while a setup is live.** On each new closed bar of an open bot setup it says whether the structure still holds (holds / weakening / broken) and why. | It never closes, changes or blocks an order (ADR-0006, exits never blocked); it only sends the note. | Notes that came before the bot's own invalidation. |
| R5 | **Post-trade review.** When a bot trade closes it reviews the trade: was the entry by the plan, what the market did, one lesson. This goes into the journal. | It records only; it changes no setting. A change to the bot stays the owner's decision. | Lessons the owner marks useful. |
| R6 | **Its own scorecard.** Every AI call is logged with its reading and its cost. A weekly card shows calls, cost (on his key), agreement with the bot, scenarios proved right / wrong, and the owner's ✅ rate. If the AI is not earning its cost, the card shows it. | Facts from ATP's own records only. | This card is itself the measure. |

Not given to the AI (unchanged, binding): placing, closing, changing or blocking any order (ADR-0006); setting lots,
stop, target or R:R (his settings only); buy / sell wording on any signal text.

Owner choice (BOT-VISION-Q4): should the AI also act as a **filter on his alerts**? For example: "send me a signal
alert only when the AI's independent reading agrees". This filters notifications, never orders. Default: no, the
alert always comes and the AI's verdict is shown on it. Turning it on is his switch, per bot.

Order of building after the Vision button (V1-V5): R1 + R2 + R3 go into V3 / V4 (the same AI call), then R6 (the
scorecard, needed to judge the spend), then R4, then R5.

## Teaching the AI (owner 2 Dec: "how will the AI be trained - make it perfect")

On his own key the model itself cannot be retrained: the providers do not offer that for this use, and it would mix his
method into a third party's model. Instead the AI is TAUGHT for every call and EXAMINED before every change. These are
the same tools that made the chart reader reliable: an answer key, one shared reader, no regression. "Perfect" means
measured on his own answer key, never a promise.

| # | Teaching tool | What it gives the AI | Where it lives |
|---|---|---|---|
| T1 | **Method pack in every call.** His method in his order (trend -> buyer / seller area -> correction pattern of weakening momentum -> commitment candle), the book rules (RULE vs GUIDE, the corrective forms by position from prompt 4), and his words for each concept. | The same rules the engine follows; no generic "technical analysis". | atp-private `method_pack` (private; never in this public repo) |
| T2 | **Engine facts with the chart.** The AI receives the image plus the engine's facts: swings at three degrees, areas with their state, the wave count with its rule results, RSI divergence. It reasons over facts, not pixels. | It cannot misread a price or invent a swing; its job is judgement. | ATP engine output (V1 drawables) |
| T3 | **His approved examples (few-shot).** For each call, the 2-3 most similar past cases that HE marked ✅ (same pattern, same position: e.g. an expanded-flat B, a wave-4 triangle), with his correct reading, are put in the call. | It learns his reading from his own charts. The set grows with every ✅. | private trade-data (charts and readings); matching like `setup_recall` |
| T4 | **Rule check on its answer.** The AI's count and areas go through the same rule validator (ew_rules: RULE = reject) and the swing snap. A reading that breaks a rule is sent back once with the rule named; if it fails again it is shown as "AI reading rejected: <rule>". | A wrong count never reaches Telegram as if it were right. | plugin `ew_rules`, server snap |
| T5 | **The exam (no-regression gate).** A fixed set of charts with known correct readings: K-A..K-E, the book answer keys, the golden cases, and his ✅ charts older than three months. Every prompt or model change runs the exam offline and is scored per item (trend, area, pattern, commitment, scenarios). A change goes live only if it scores at least as well as the current one on every section. The scores go on the R6 card. | Steady improvement, never a silent step back. | `backend/evals` harness (exists: runner + baselines) with a private answer key |
| T6 | **Feedback loop.** His ✅ / ❌ (one tap on Telegram) and the market's outcome (which scenario the price proved) are stored per call. Every ❌ with his one-line reason becomes an exam item (T5), and with his ✅ a new example (T3). Weak sections on the card show what to teach next. | It learns from its mistakes on his charts. | private store + R6 card |

**T7 Self-learning memory (owner 2 Dec: "it saves its own analysis and makes fewer mistakes from it").**
The AI keeps its own record and learns from it without waiting for him on every case:
1. **Save.** Every AI reading is stored with the chart's facts at that bar, its scenarios with their cancel levels and
   its plan words. These are his data in his private store; they never leave it.
2. **Judge by the market.** Later closed bars decide each reading automatically: which scenario the price proved,
   whether a cancel level was hit first, whether the area held. There is no look-ahead: a reading is judged only on
   bars after its own bar. The result is right / wrong / not decided yet.
3. **Its own lesson.** For every wrong reading the AI writes a short lesson in a fixed form: "I read <pattern> at
   <position>; the market did <what>; the sign I missed was <structure fact>". The lesson is checked like any answer
   (T4: it must not contradict a book RULE or his method pack; numbers come from the chart).
4. **Recall.** For a new chart, the lessons from the most similar past cases (same pattern and position, same kind of
   area) are put into the call next to his ✅ examples, marked "AI's own lesson" so they never pass as his approval.
5. **Live only through the exam.** New lessons wait in a "trial" set. Each week the exam (T5) runs with and without
   them; the trial set goes live only if the score rises with no section falling. A lesson that hurts the score is
   dropped. So self-training can only improve the AI, never drift it.
6. **He stays in charge.** The R6 card lists the week's new lessons; one tap removes any lesson. His ✅ / ❌ always
   overrides the AI's own judgement of a case.

Model choice: the same exam is run on each provider / model he can use, and the card shows each one's score per rupee;
he picks the model.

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
4. Q4 AI as a filter on his alerts ("alert me only when the AI agrees"), per bot? Default: off; the verdict is shown on
   every alert.
5. Q5 Teaching examples: only charts HE marked ✅ go into the examples, and the market-proved readings go into the
   exam. Updated default after "self training": the AI's own lessons (T7) are also used, marked as the AI's own, and
   only after they pass the exam; one tap removes any lesson.
