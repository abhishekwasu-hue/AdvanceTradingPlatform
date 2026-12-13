# Investing repo audit (owner order 12 Dec): what can come into ATP

Source: the owner's public `Investing` repo (Streamlit "Alpha Quant Pro Terminal", about 190 KB of Python, plus two
unrelated side projects, `digital-marketplace` and `digital-product-factory`, which are out of scope). Audit only: nothing
is built until the owner picks items (OWNER_RULES A.5, D.1).

## What the Investing repo is
- Universe: 100 NSE stocks in 11 hand-made theme baskets (`investment_master_mapping.csv`): Banking, Sugar, Infra / CapGoods,
  Green energy, Defence, Auto / EV, Metals, IT, Railway, Energy, Alcoholic beverages.
- Data: NSE daily OHLC + delivery % + number of trades via `jugaad-data` (`investment_database.py`); fundamentals from Yahoo
  Finance; RSS news; crude / DXY.
- Short-term ideas (Daily): price + volume breakout, Supertrend flip, "healthy correction vs structural fall" triage.
- Long-term ideas (Weekly / Monthly): the same engine resampled; the weekly "Nifty 1000 long-term" workflow
  (`.github/workflows/investment_clock.yml`) calls `investment_reporter.py`, which does not exist, so it never produced output.
- Daily digest: a GitHub Actions job (weekdays) scores each basket and commits `daily_reports/latest_digest.json`. It runs;
  the AI commentary is off (no key set).

## Idea-by-idea against ATP
| # | Investing idea (file) | ATP today | Verdict |
|---|---|---|---|
| 1 | Daily delivery % and number of trades per stock (`investment_database.py`) | `market_lake/bhavcopy.py` reads the full bhavcopy (`sec_bhavdata_full`) but does not keep DELIV_PER / NO_OF_TRADES; `daily_report/inputs.py` sets `delivery_pct=None` | GAP: copy the concept, from ATP's own bhavcopy (not jugaad-data) |
| 2 | Correction vs fall triage: drop from the high 5-15 % with 15-day delivery >= 65-68 % and trades below average = "healthy correction"; drop > 15 % with rising trades = "structural fall" (`investment_technical.py` 247-262, `investment_screener.py`; the code calls it the owner's own rule) | none | GAP: needs item 1; as a screener template with every number a user setting; neutral wording (no "big players are buying") |
| 3 | 11 theme baskets, 100 stocks (`investment_master_mapping.csv`) | sectors are the NSE classification; `watchlists/system.py` has system lists | GAP (small): ready-made theme watchlists (data only) |
| 4 | Basket breadth with change vs the previous day and "most improved" (`daily_scan_agent.py` 221-248) | `daily_report/inputs.py` `sectors()`: today only (average change, advances / declines) | GAP (small): add the change vs the previous report |
| 5 | Per-stock PDF research report (chart + fundamentals + news), sent on a breakout (`report_pdf_generator.py`) | no PDF engine | GAP (optional) |
| 6 | Supertrend flip (`investment_technical.py` 6-92) | `Supertrend` / `SupertrendDir` in the screener registry | covered |
| 7 | Price + volume breakout (140-183) | `screener/breakouts` | covered |
| 8 | S/R clustered by touches (93-138) | `support_resistance/zones.py` (touches, score) | covered |
| 9 | Wyckoff phase (6-bar range check) | `screener/wyckoff_gate.py`, `wyckoff_scanners.py` | covered (ATP's is fuller) |
| 10 | Fundamentals, pros / cons, quarterly and 5-year tables (Yahoo) | `fundamentals/engines` (valuation, statement analysis, SWOT, red flags, peers) | covered (ATP's is fuller; Yahoo data is not for commercial use) |
| 11 | Crude / DXY; FPI sector flows from a manual CSV | `ai/global_cues.py`; no FPI sector flows | covered / low value |
| 12 | RSS news + keyword sentiment | `news_feed` (classify, feedback) | covered |
| 13 | Holiday skip, retry, sanity check, stale-data banner, schema version | `daily_report/check.py`, market calendar | covered |
| 14 | Login, Free / Pro, Razorpay; Upstox / Kite / Angel adapters | `billing`, `plans`, `brokers` | covered |

## Code vs concept
- Copy code: none as is. It is Streamlit-bound, uses fixed numbers inside the logic, Marathi UI strings, and data sources
  ATP does not use (jugaad-data, Yahoo). ATP rules need numbers as settings, English UI, and its own data path.
- Copy concepts / data: items 1-4 (and 5 if wanted). The theme list (item 3) can be copied as data.

## Suggested order (if the owner says yes)
1. Item 1 (delivery % + trades in the market lake) - the base for item 2 and for the daily report's empty delivery column.
2. Item 2 as a screener template (Daily for short term; Weekly for long term), numbers as settings.
3. Items 3 and 4 (small).
4. Item 5 only on request.
