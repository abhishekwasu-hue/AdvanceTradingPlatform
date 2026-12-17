# BSK-TRIG - basket entry on an index trigger (plan for discussion, no build before the owner's OK)

Owner order: INBOX 2026-12-17 ("NIFTY crosses 25,000 -> the basket executes"; crosses above / crosses below / greater than /
less than on the index LTP; every-second LTP for the three indices). Order path = major change (OWNER_RULES A.6).

## 1. What already exists (audit, file:line on main 08c62388e)
| Piece | Today | Gap for this order |
|---|---|---|
| Trigger plans (`app/execution/trigger_plans.py`, table `trigger_plans`, routes `/api/trigger-plans`, flag `trigger_plans` - ON on the site) | condition on the underlying (ABOVE / BELOW, by TOUCH or by candle CLOSE, optional time window, valid until) -> up to 12 F&O orders -> exits; fires ONCE (ARMED -> TRIGGERED conditional update); AUTO or "ask me first" (in-app + Telegram) | no true "crosses" (TOUCH fires at once when price is already beyond the level at arming); orders placed one by one, not through the basket's execute; PAPER only; only from the Copilot plan panel |
| Basket execute (`app/paper/fno_basket.py:488`) | whole-basket preview (one leg cannot be placed -> nothing placed), hedge-first order, smart execution, LIVE margin check, groups legs, combined exits; PAPER / LIVE per call | called only by the HTTP route (a click) |
| Tick evaluator (`trigger_engine.tick_pass`, every `TRIGGER_TICK_SECONDS` = 1 s) | fires plans on live ticks (stale > 5 s ignored); else the 60 s worker cycle with a REST price | the plan's index is NOT kept streaming (`ensure_org` adds deployments, open trades, exits, open browser tabs - not a plan's watch symbol) |
| Index LTP on screen | Dashboard strip polled every 15 s; Terminal spot = live tick, else a 5 s poll | not every second for all three indices |
| Guards on every entry (`fno_ticket.assess / place`) | kill switches, daily loss lockout, entries / day, F&O ban, Risk Guardian, approval-only mode, PAPER lock (`live_trading`, owner organisation only) | none - reused as is; exits never blocked (ADR-0004) |

## 2. Proposed build (extend Trigger plans; no second engine)
1. **Conditions** (user picks one; the level is his own number): `crosses above`, `crosses below` (fire only on a move from one
   side of the level to the other AFTER arming; armed while already beyond = waits for price to come back and cross),
   `greater than`, `less than` (fire on the first fresh tick where it holds, also at once if it already holds - the form says
   so before saving). Source = the index LTP (NIFTY 50, NIFTY BANK, SENSEX); a tick older than 5 s never fires a plan.
2. **Action "Execute basket"**: a plan may hold a saved basket instead of loose orders; on fire the server calls the SAME
   `fno_basket.execute` the Place button calls (preview all-or-nothing, hedge-first, smart execution, combined exits),
   `origin = AUTOMATIC`, a fixed `basket_ref = plan-<id>` (idempotent: a retry never places twice).
3. **Mode**: each basket trigger stores PAPER or LIVE (default PAPER). LIVE passes every existing LIVE gate (the one switch,
   owner organisation, margin, risk, kill switches); nothing new can open LIVE. Same code path for both.
4. **Data**: every armed plan's index joins the server stream (`ensure_org` += armed plans' watch symbols), so it fires
   without a browser open. The three index LTPs on the Terminal / Dashboard move on live ticks (every second), polling
   only as the fallback.
5. **UI (behind `ui_v2` + `trigger_plans`)**: in the Basket panel, "Entry on trigger": index, condition, level, valid until
   (default: today's close), mode, "Fire by itself / Ask me first"; an "Armed triggers" list (live distance to the level,
   pause / cancel); Telegram + in-app note on fire, with what was placed or why nothing was placed.
6. **Tests**: crosses vs greater-than at arming; once-only under two workers; stale tick no fire; basket refusal = nothing
   placed; LIVE refused when the switch / organisation / margin says no; PAPER proof run on the site (fire log + Positions).

## 3. Owner decisions (defaults in brackets) - OPEN_QUESTIONS BSK-Q1..Q3
- BSK-Q1 LIVE: [PAPER only in the first build; LIVE selectable after three PAPER fires he has reviewed - his words switch it].
- BSK-Q2 "crosses" meaning: [as item 1 - crosses = a move through the level after arming; greater / less than = fires at once if
  already true].
- BSK-Q3 Without a fresh tick (stream down): [the plan waits; it never fires on the 60 s REST fallback; he gets one
  "trigger feed delayed" note].

Migration: yes (columns on `trigger_plans` for the basket / mode / previous side) - deploy after 15:30 IST.
