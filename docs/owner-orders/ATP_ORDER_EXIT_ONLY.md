# ATP order EXIT-ONLY (owner, 14 Dec) - verbatim

OWNER ORDER (14 Dec): a position closes ONLY by (1) the stop-loss the user set, (2) the target the user set, or (3) the
contract's expiry at the market close. No other automatic exit.

Owner report (PAPER, Telegram): "[WARNING] LONG position closed: NIFTY 25450 PE 15 DEC 26 - Premium floor - whole basket
at 4.95, P&L -750.08, 14 Dec 15:14 IST". The bought hedge leg's premium fell to a "floor" and the WHOLE basket was closed.

Code read (ATP main): trading/exit_logic.check_contract_exit exits a bought option whose premium falls to trade.stop_loss
("Premium floor") and a sold option whose premium rises to it ("Premium ceiling"), independent of the structure's
stop / target; position_monitor then closes the whole basket when that leg is a hedge (unhedging -> _close_basket),
except when the floor is only the one-tick "no stop" stand-in (has_own_stop). So this hedge carried a premium stop above
one tick - its origin is to be found.

STEP 0 (no code): for that basket - where the hedge leg's stop_loss value came from (which setting / template / ticket /
default wrote it); every leg's stops; why the whole basket followed. Then a complete list of EVERY automatic exit reason
in the code (position monitor, trigger engine, group exits, guardian / risk engine, plans / vision, kill switch, square-off,
expiry, reconcile, emergency): for each - who sets it (the user's own setting, or AiAlgoDesk by itself), default, and
whether it can close a position without the user's stop / target. Wait for the owner's APPROVED.

BUILD (after APPROVED):
1. Allowed exits only: the user's own stop-loss and target (single leg: per leg; a hedged structure: the structure /
   combined stop and target the user set), and expiry at the market close. An exit the USER switched on himself in a
   setting (e.g. his own kill switch, his vision-plan exit choices) stays - it is his stop / target in another form; the
   Step 0 list marks each one and the owner confirms.
2. Removed: any exit AiAlgoDesk adds by itself - premium floor / ceiling on a leg of a structure, "breached short strike",
   structure stop he did not set, time exits he did not set, auto square-off before the close.
3. A hedge leg never carries its own premium stop inside a structure, and a single leg never closes a whole basket.
4. Expiry: a position in an expiring contract is closed at the market close of the expiry day (PAPER: at the
   exchange's closing / settlement value; LIVE: left to exchange settlement unless the user set his own earlier exit) -
   never before the close by itself.
5. Existing open positions: report which carry such stops now; remove them only after the owner's APPROVED (no silent
   change to a running LIVE position).
Tests: a hedge premium falling to any value never closes anything; only user stop / target / expiry close; expiry closes
at the close; the user's own kill switch still works. Proof: the Step 0 table; a PAPER spread where the hedge decays to
near zero and nothing closes.
