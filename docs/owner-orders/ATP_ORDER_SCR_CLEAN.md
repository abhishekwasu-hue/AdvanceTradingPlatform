OWNER ORDER (14 Dec): Find setups (screener) - make it production grade and book-based. Full audit with every screen:
trade-data handover/atp/ATP_FIND_SETUPS_AUDIT_14Dec.md (read it first). Research only stays research only (ADR-0006).

Step 0 - report first, no code: confirm or correct the audit item by item from the code and data (behaviour, not names);
for F3 say whether the evidence / fitness tags are stale or the feature is unfinished; for F5 send a short plan (one detector
per idea shared by Find setups and Strategy templates, parity test, order of work); list saved screens / alerts / history
rows that use each id to be merged. Wait for the owner's APPROVED.

Step 1 - duplicates
 a) Mirror fix (F1): every explicit long / short twin becomes ONE screen, direction "both", with a Side filter
    (Long / Short / Both); the generated "(mirror, down side)" only for screens without a twin. Direction tags follow
    the one screen (fixes F7).
 b) Merges per audit section 3 (one screen per idea; timeframe, range length, channel length, gap kind, side and mode
    become settings). Old ids resolve to the merged screen with the matching settings, so saved screens, alerts and
    history keep working. Pairs listed "kept apart" stay apart.
 c) Formerly unsourced, now sourced (audit section 6, owner decision): intraday.rsi_extreme and breakouts_bk3.daily_rsi_adx_regime
    = Wilder, New Concepts in Technical Trading Systems (RSI 14, 70 / 30; ADX = strength only, DI = direction); TTM = Carter,
    Mastering the Trade ch. 11 (Bollinger fully inside Keltner = squeeze on, fires when outside) as the Keltner mode of the one
    squeeze screen; intraday.circuit_watch = exchange-data screen with the NSE price-band rule as its source (no band on
    stocks with derivatives: on an F&O-only list the card says so). Nothing hidden.
Step 2 - books (F4): a `sources` entry on every visible screen (book, chapter / section, owner's copy page) from
 trade-data research/books + notes and research R-10; the loader refuses a screen without one (the legends rule for all).
 Every number = book value, or a setting labelled "not from the book". The library card shows the book name; group by book.
Step 3 - Template tab (F6): retire the 3 generic starters (ids kept resolvable); the tab lists the book-sourced starting
 points from the strategy-template cleanup order (ATP_ORDER_template_cleanup.md), grouped by book; each fills Conditions,
 nothing runs on its own.
Step 4 - shared detectors (F5), after the plan is APPROVED: one detector per idea used by both the screener and the strategy
 templates; parity test that a template's setup fires exactly when its ready scan matches on the same closed bars.
Step 5 - fixes: F3 tags / feature; F8 phone (chat button must not cover "Show"; last text not cut by the bottom bar);
 F9 "Own words" example follows the picked list; F10 index symbols use near-month futures volume for every volume rule,
 else the card says the volume rule is not available.
Step 6 - tests per visible screen: book-figure golden case where the library has it, must-match / must-not-match, Side
 mirror, closed bars only (no look-ahead), warm-up, parity scan = alert = evidence chart.
Proof: Find setups library before / after (count of cards, phone 360 px + desktop), 3 screens' source cards, one merged old
id still running from a saved screen, test counts. No user data migrated.
