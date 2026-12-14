OWNER ORDER (14 Dec): plain names for every scan (Find setups) and every strategy template. Applies on top of
ATP_ORDER_find_setups_cleanup.md and ATP_ORDER_template_cleanup.md and REPLACES their "show the book name on the card /
group the library by book" lines.

Rule (general, for every present and future scan / template):
1. The name says what the scan / strategy finds on the chart, in plain words a trader understands at a glance
   (what price does + side where it matters). Short: up to about 6 words.
2. No person, author, book, course or brand names in the name or on the card (e.g. "-style" names after traders, TTM,
   Fallen angel, Turtle, Darvas). No bare jargon or acronyms as the whole name (UTAD, LPSY, SOS, VCP, NR7, ORB, ABCD,
   BOS / CHoCH, missing link, baston). Indicator names are allowed because they are what is measured (RSI, MACD, VWAP,
   moving average, Bollinger, ADX, Stochastic, Supertrend, Parabolic SAR).
3. The source (book, chapter, page) and the classic term stay in the details panel only: "Also known as: <term>" and
   "Source: <book>". The `sources` / `evidence` requirement is unchanged.
4. The library is grouped by what the scan does (Breakout, Pullback, Reversal, Range, Trend, Momentum, Volume, Levels,
   Value / fundamentals), not by book or author.
5. Old ids are unchanged (only `name` changes); saved screens, alerts, history and deployments keep working and show the
   new name. Tests: a name check that fails on any name in the banned list of rule 2 (person / book / brand names and the
   bare acronyms), and on a name longer than 8 words.

Tables A (strategy templates, 47 rows) and B (Find setups scans, 88 rows): the owner's message of 14 Dec, kept verbatim in
the private trade-data repo at handover/atp/ATP_ORDER_plain_names.md (it carries author and book names in the
"Also known as" column, which stay out of this public repo's card text by rule 2).

Proof: library screenshots (phone 360 px + desktop) showing the plain names, grouping by what the scan does, and one details
panel with "Also known as" and "Source"; the name-check test.
