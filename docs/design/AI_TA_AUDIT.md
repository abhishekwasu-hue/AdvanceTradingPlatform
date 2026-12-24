# AI-TA audit: the AI assistant as a market researcher / technical analyst

Owner order 24 Dec (INBOX, AI-TA). This is an audit only; nothing is built until the owner decides.
Evidence: code on main at the date of the order; TradingView's own pages (URLs at the end).

## 1. How it works today (code evidence)

| Part | Today | Evidence |
|---|---|---|
| Top-bar "AI" button | Opens a sheet (Read this chart / Analyze chart / Ask the Copilot). The Copilot link carries only the symbol, not the timeframe | `frontend/src/shell/askAiEntry.tsx:93-95`, `TopBarV2.tsx:237` |
| Request | `POST /api/ai/chat` with page, symbol, timeframe, object; the chart itself (visible bars, drawings, overlays) is not sent | `copilot/chat/model.ts:238`, `ai/chat_routes.py:42-56`, `ai/ask_context.py:122-127` |
| Planner | Native tool loop: 6 steps, 12 tool calls, 60 s, 4000 tokens per step; one rewrite retry, then rule answers | `ai/agent.py:84-90, 384-420` |
| Model | Task "copilot" = tier "fast" = Sonnet-class, effort LOW (adaptive thinking, 2000 thinking tokens); override by env | `ai/providers.py:50-60` |
| Keys | User's own key -> organisation key -> platform key (rupee caps) -> rules only | `ai/resolve.py:224-243`, `ai/platform_key.py` |
| Persona | "Research assistant" that describes tool data; strong guards (every number from a tool, no buy / sell / targets). No technical-analysis method (top-down, confluence, patterns, scenarios) | `ai/agent.py:38-75`, `ai/languages.py:49-56` |
| Price data | `get_candles` returns only the last 5 bars | `ai/tools/market.py:29,174` |
| Structure | `get_chart_structure` (BOS / CHoCH, swings) for 15m / 1h / 1d only; `get_market_zones`; `get_engine_read`; `get_amw_a1_read` (labels) | `ai/tools/copilot.py`, `ai/tools/amw_read.py` |
| Output | Grounding + claim checks, output filter, cards drawn by code; no streaming; no thumbs up / down | `ai/grounding.py`, `ai/output_filter.py`, `copilot/chat/` |
| Evals | Safety / grounding sets in CI; no set that grades the quality of an analysis | `backend/evals/sets`, `baselines.json` |

### Detectors that exist in the repo but the AI cannot use

| Concept | Detector | AI tool? |
|---|---|---|
| Support / resistance, swings | `support_resistance/engine.py`, `price_action/causal_swings.py` | Yes (structure, zones) |
| Trend lines | `price_action/trendlines.py` | No (dropped by `summarise_structure`) |
| Candlestick patterns | `price_action/candlestick_patterns.py` | No |
| Chart patterns (triangle, channel, wedge) | `price_action/legs.py`, AMW layer | Labels only |
| Elliott wave / Fibonacci | `price_action/elliott_rules.py`, `waves/counter.py`, `fib_ew.py`, `fib_levels.py` | Labels only (AMW) |
| RSI divergence | AMW drawables, `ai/market_study.py` | Labels only, no values |
| Volume / VSA / Wyckoff / liquidity | `price_action/vsa.py`, `wyckoff.py`, `liquidity.py` | No |

Not known from the code (needs the live setting): which key and model the production server uses
(`AI_ANTHROPIC_*_MODEL`, `AI_PLATFORM_API_KEY`), and whether `copilot_agent` is ON for the owner's organisation.

## 2. Reference: TradingView AI Copilot (official pages)

- Beta 2 Apr 2026 (browser extension); built in on 28 Sep 2026 as a Supercharts side panel (web / desktop).
- Reads the user's ACTIVE chart: symbol, timeframe, visible range, indicators, drawings. "Every number in its answers is grounded
  in TradingView data."
- Acts on the chart: draws levels, trendlines, Fibonacci, patterns; adds / configures indicators; creates alerts and watchlists;
  writes Pine Script; natural-language screener; multi-timeframe trend, key levels, RSI divergence, fundamentals, news.
- "An assistant, not an advisor"; thumbs up / down and report; a paid add-on with a monthly usage cap.
- It also writes "trade plans with entry, stop, targets and position sizing" - ATP never does this (SEBI; CLAUDE.md section 3).

Others: TrendSpider computes trendlines, 100+ candlestick patterns and chart patterns with CODE and lets its assistant explain
them; Zerodha Kite MCP gives data access only. Research: vision models reading chart images are near coin-flip on direction and
name few patterns correctly, so levels and patterns must be computed by code, and the model only explains them.

## 3. Gap list (ATP vs the reference)

1. No chart context: the assistant does not know the timeframe, visible range or drawings on the user's screen.
2. Thin data: 5 candles; detectors for trendlines, candles, patterns, waves, divergence, volume are not exposed.
3. No analyst method in the prompt: no top-down read, no confluence, no scenario framing in structure words.
4. Model at low effort on the fast tier for multi-step analysis.
5. No streaming: the user waits up to 60 s with nothing shown.
6. Answers are not drawn on the user's chart.
7. No feedback (thumbs) and no analysis-quality eval set.

## 4. Proposed plan (owner decides; each step a small PR behind its own flag)

| Step | What | Effect |
|---|---|---|
| A1 Chart context | Every AI button sends symbol, timeframe, visible range, overlays on (one "chart context" packet); top-bar link keeps the timeframe | The analyst reads the chart the trader is looking at |
| A2 TA snapshot tool | One tool `get_ta_snapshot(symbol, timeframes)` bundling the existing detectors: S/R and areas, trend lines, chart patterns, recent candlestick patterns, Elliott / AMW read, RSI divergence with values, volume; 5m and weekly added | Every statement rests on code-computed evidence |
| A3 Analyst method | Prompt: top-down (higher timeframe first), trend -> area -> correction pattern -> commitment candle, confluence, two scenarios in structure words, "what would change this view"; fixed answer layout (Trend / Areas / Patterns / Candles / Scenarios) | A technical analyst, not a describer |
| A4 Model + speed | Chart-analysis questions on the strong tier (or fast tier at medium / high effort); streaming with visible steps; cache the tool list | Better reasoning; first words within seconds |
| A5 Draw on chart | The areas / lines in an answer drawn on the user's chart as an overlay (never an order) | "Show me" like TradingView |
| A6 Quality loop | Thumbs up / down + report; a technical-analysis eval set graded for correctness against detector output; cost per answer on the admin page | Measurable quality, tuned over time |

Unchanged rules: information and education only; no buy / sell / entry / stop / target wording; the user's own signals may show the
area as a price range; AI never places, blocks or changes orders.

## 5. Sources
- https://www.tradingview.com/blog/en/ai-copilot-now-on-tradingview-61231/
- https://www.tradingview.com/blog/en/tradingview-ai-chart-copilot-beta-57730/
- https://www.tradingview.com/support/solutions/43000795131-getting-started-with-ai-copilot/
- https://www.tradingview.com/support/solutions/43000795135-create-indicators-and-strategies-with-ai-copilot/
- https://help.trendspider.com/kb/automated-technical-analysis
- https://trendspider.com/blog/sidekick-trading-ai/
- https://zerodha.com/products/mcp/
- https://zenodo.org/records/19697762
- https://www.sebi.gov.in/legal/circulars/may-2026/norms-for-sharing-and-usage-of-price-data-for-educational-purposes_101293.html
