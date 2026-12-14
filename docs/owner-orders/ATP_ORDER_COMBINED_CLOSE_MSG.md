OWNER REPORT (14 Dec, Telegram): a hedged position closed on its combined stop-loss (both legs closed), yet the message read
"[WARNING] SHORT position closed: NIFTY 25800 PE 15 DEC 26 - Combined stop-loss at 76.9, P&L -5507.31". The owner: a
"combined" stop-loss must show the value of both legs together; the message is wrong.

Cause (code read, ATP main):
- trigger_engine._close_group_legs calls position_monitor.close_group, which calls close_position per leg; close_position
  sends its OWN notification per leg: "<direction> position closed: <symbol>" / "<reason> at <that leg's exit price>, P&L
  <that leg's P&L>". So "Combined stop-loss at 76.9" is the sold leg's own exit price and -5507.31 its own P&L, not the
  combined value or the net P&L; the hedge gets a separate message.
- Severity = WARNING whenever the leg's P&L < 0, so a normal planned exit is labelled "[WARNING]".
- The group's own summary ("Combined stop-loss: N legs closed ... It fired at <value>") carries no net P&L and no legs.

Fix (general rule for every multi-leg close: combined exit, "exit all" of a structure, vision / plan exits):
1. Legs closed together send NO per-leg message; ONE message for the position:
   title "<Structure> closed - <reason>" (e.g. Bull put spread closed - Combined stop-loss);
   lines: each leg "SELL/BUY <symbol>: entry -> exit, P&L"; "Net credit at entry"; "Combined value at exit" (the same
   net value the combined exit watches, and the level it fired at); "Net P&L (after charges)" = sum of the legs; exit time;
   mode PAPER / LIVE; "Open in app".
2. Severity: a planned exit (target, stop-loss, combined exit, user exit, plan exit) = normal, never "[WARNING]", whatever
   the P&L sign; loss / profit shown by colour or sign only. WARNING / CRITICAL only for a real problem (a leg left open,
   no price, broker order uncertain) - those keep their own alert.
3. A single-leg position keeps one message, with the same severity rule.
4. The in-app notification list and Telegram show the same single message.
Tests: two-leg and four-leg combined SL / target -> exactly one message with every leg and the correct net values (sum
checks); a leg left open -> the problem alert plus no false "closed" summary; single leg unchanged; no "[WARNING]" on a
planned loss exit. Proof: Telegram screenshot of a PAPER combined exit (both legs) and the in-app notification.
