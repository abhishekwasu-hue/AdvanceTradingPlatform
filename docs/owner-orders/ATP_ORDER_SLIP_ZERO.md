# ATP_ORDER_SLIP_ZERO - closed positions with their stop; zero software slippage (owner, 14 Dec)

Roadmap: SLIP-ZERO. Status lives only in docs/ROADMAP.md. Related: ATP_ORDER_COMBINED_CLOSE_MSG.md (CLOSE-MSG; the order
text below calls it "ATP_ORDER_combined_exit_message.md").

## Order text (verbatim)

OWNER ORDER (14 Dec): closed positions with their stop in Positions; AiAlgoDesk's own share of slippage must be zero
(PAPER and LIVE). What the broker / market does after our order reaches the exchange is the broker's part.

Owner report: combined stop-loss set at Rs 2,500 on a 2-leg NIFTY spread (PAPER); the exit message showed P&L -5,507.31.
Note (overseer, from code): that message carried the SOLD leg's own P&L only (see ATP_ORDER_combined_exit_message.md),
so the net loss may differ - Step 0 must establish the real net figure before any conclusion.

STEP 0 - forensic report on that exit (no code; numbers from the database and logs):
 the GroupExitRecord: measure (MTM / net premium / spot), check (TOUCH / CLOSE + timeframe), stop value, trailing, mode;
 each leg: entry, exit price, qty, charges, P&L; NET P&L; the value it fired at (fired_value) vs the stop;
 the time line: first reading beyond the stop -> fired -> each leg sent -> each leg booked, with the price source of each
 reading (1-second tick pass vs 60-second worker cycle get_ltp), the tick age, and whether every leg's option was in the
 live tick stream; whether the user's own paper slippage setting moved the fills (and its value); any other
 adjustment on the fill. Split the gap (net loss - set stop) into: (a) software delay = value when first crossed vs
 value when fired; (b) fill model = value fired vs booked fills; (c) market move. Wait for the owner's APPROVED.

BUILD (after APPROVED)
1. Positions tab: a "Closed today" section under the open positions (filter: today / this week / all), one card per
   position (structure, not per leg): legs with entry -> exit, exit reason, the stop the user set (measure + value),
   the value it fired at, realised NET P&L, and "Slippage = realised - set stop" split into software delay / fill / market
   as in Step 0; times crossed / fired / sent / filled. Phone layout checked.
2. Software share -> zero:
   a. While a combined exit (or any stop) is armed, every leg's contract is kept in the live tick stream; the 1-second
      tick pass evaluates it; a reading older than TRIGGER_TICK_MAX_AGE_SECONDS is never used to judge - fall back to a
      fresh quote at once and alert if none (no silent 60-second wait).
   b. On fire, all legs go out in the same pass without waiting on each other's booking (sold legs first in submission
      order only); LIVE: marketable limit orders with the protection buffer from the user's own setting (exchanges do not
      accept SL-M on options), re-priced until filled; the existing incomplete-structure alert stays.
   c. PAPER fill = the price a real order would get at that moment: buy-back at the ask, sell at the bid of the live tick
      at the fire time (LTP only when no depth), plus the user's own slippage setting if he saved one - nothing else.
      Label the fill source on the card.
3. Exchange-side backstop (LIVE, owner setting, default OFF - for his decision): at entry, a stop-loss-limit (SL-L) order
   resting at the exchange on each SOLD leg, at the price that leg would have at the combined stop (computed at entry,
   updated when the stop trails); cancelled the moment AiAlgoDesk's own combined exit fires or the position closes
   (one-cancels-other in our engine). It protects if our server or the data feed stops. Report per broker (Upstox /
   Zerodha / others) whether the API accepts it for index options and for BSE (SENSEX) options.
4. The broker part (after the order reaches the exchange: queue, spread, partial fills) is recorded but labelled
   "broker / market", never mixed into the software figure.
Tests: tick-age fallback; all legs sent in one pass; paper bid/ask fill; slippage split adds up; backstop placed /
cancelled / OCO; closed-section card. Proof: the Step 0 table; phone 360 px + desktop screenshots of Closed today; a
PAPER combined exit showing software delay ~ 0.

## Notes (Claude, from the code - Step 0 part 1)
- The report with the code findings and the owner's server numbers: trade-data handover/atp/ATP_SLIP_ZERO_STEP0_REPORT.md.
- Item 3 (exchange-side backstop) changes the LIVE order path: it waits for the owner's decision (default OFF, SLIP-ZERO-Q1).
