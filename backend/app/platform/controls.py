"""Phase M / V4.13: platform-wide operator controls, read on every new entry.

- **Maintenance mode**: no new entries anywhere (PAPER or LIVE); exits, monitoring and the API
  keep working; the UI shows the operator's message. Distinct from the global kill switch: this is
  planned and announced, the kill switch is the emergency stop.
- **Disabled brokers**: no new LIVE entries through a named broker (its API is degraded, or the
  operator is rotating credentials). Exits still go through.
- **Per-user trading disable** lives on `users.trading_disabled_reason` (set by the tenant OWNER
  or a platform admin) and is checked here too.
"""
import json
import math
from typing import Dict, List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.log import write_audit_log
from app.db.models import PlatformControlRecord, User
from app.platform import deployment_phase

KEY_MAINTENANCE = "maintenance_mode"
KEY_DISABLED_BROKERS = "disabled_brokers"


async def _get(session: AsyncSession, key: str) -> Dict:
    row = await session.get(PlatformControlRecord, key)
    if row is None:
        return {}
    try:
        value = json.loads(row.value_json or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}       # a malformed row reads as unset (never a crash)


async def _set(session: AsyncSession, key: str, value: Dict, user: Optional[User]) -> None:
    row = await session.get(PlatformControlRecord, key)
    if row is None:
        row = PlatformControlRecord(key=key)
        session.add(row)
    row.value_json = json.dumps(value)
    row.updated_by = user.id if user else None


async def status(session: AsyncSession) -> Dict:
    maintenance = await _get(session, KEY_MAINTENANCE)
    brokers = await _get(session, KEY_DISABLED_BROKERS)
    return {"maintenance_mode": bool(maintenance.get("on")), "maintenance_message": maintenance.get("message") or None,
            "disabled_brokers": sorted(brokers.get("names") or [])}


async def set_maintenance(session: AsyncSession, user: User, *, on: bool, message: Optional[str]) -> Dict:
    await _set(session, KEY_MAINTENANCE, {"on": on, "message": (message or "").strip()[:300]}, user)
    await write_audit_log(session, None, user.id, "maintenance_mode_" + ("on" if on else "off"), (message or "")[:200])
    await session.commit()
    return await status(session)


async def set_disabled_brokers(session: AsyncSession, user: User, names: List[str]) -> Dict:
    clean = sorted({n.strip().lower() for n in names if n and n.strip()})
    await _set(session, KEY_DISABLED_BROKERS, {"names": clean}, user)
    await write_audit_log(session, None, user.id, "brokers_disabled", ",".join(clean) or "-")
    await session.commit()
    return await status(session)


async def entry_blocks(session: AsyncSession, *, user: Optional[User], mode: str, broker_name: Optional[str]) -> List[str]:
    """Reasons a new entry is refused by platform controls (empty when none apply)."""
    reasons: List[str] = []
    current = await status(session)
    if current["maintenance_mode"]:
        reasons.append("Platform maintenance: no new entries" + (f" - {current['maintenance_message']}" if current["maintenance_message"] else ""))
    if mode == "LIVE":
        # Z10-c / LIVE-1: the PAPER-only lock, derived from the one live switch (live_trading OFF = locked). Entries only -
        # exits never come here. B1 (owner 14 Nov): the lock also holds for every organisation that is not the owner's.
        from app.platform import phase0_lock
        tenant_id = user.tenant_id if user is not None else None
        if await phase0_lock.is_on(session, tenant_id):
            reasons.append(phase0_lock.reason(tenant_id))
    if mode == "LIVE" and broker_name and broker_name.lower() in current["disabled_brokers"]:
        reasons.append(f"Broker {broker_name} is disabled by the platform operator - LIVE entries refused")
    if user is not None and user.trading_disabled_reason:
        reasons.append(f"Trading disabled for this user: {user.trading_disabled_reason}")
    return reasons


# --- Phase N4: feature flags ---------------------------------------------------------------------
# Kill-flag semantics: a feature is ON unless the operator turned its flag off, optionally keeping
# it on for an allow-list of tenants (staged rollouts / beta access). Unknown flags are ON.
KEY_FEATURE_FLAGS = "feature_flags"

FEATURE_FLAGS: Dict[str, str] = {
    "ai_copilot": "AI strategy drafts, regime engine and monitoring agent",
    # BOT-VISION (owner 2 Dec; docs/plans/BOT-VISION-PLAN.md; needs `ui_v2`): a Vision button on each bot - its logic
    # drawn on the chart (V1: GET /api/deployments/{id}/drawables), then the AI reading on his own key and Telegram (V3-V4).
    # Reads only: never places, changes or blocks an order (ADR-0006). OFF: the drawables route answers 404, no button.
    "bot_vision_button": "Vision button on each bot: its logic drawn on the chart, the AI reading on your own key and Telegram",
    "marketplace": "Strategy marketplace listings and subscriptions",
    "public_api": "Public REST API keys and /api/public/v1",
    "backtest_optimizer": "Parameter optimisation grid runs",
    "live_trading": "The one live switch. Live through AiAlgoDesk: your own organisation only (every other organisation: PAPER, and Trade in your broker app); OFF = PAPER only (exits always work)",
    # Z10-c (Phase 0): the PAPER-only lock (app/platform/phase0_lock.py). OFF by default. The one exception is the explicit
    # Phase 0 deployment mode (ATP_DEPLOYMENT_PHASE=phase0, app/platform/deployment_phase.py, owner decision 2026-10-12):
    # it seeds this flag ON and `live_trading` OFF where no entry is stored - the restrictive direction only.
    # LIVE-1: no longer a switch of its own - it is derived from live_trading (feature_flags) and set_flag refuses it.
    "phase0_paper_only": "PAPER-only lock, follows live_trading (on while live_trading is off): every new LIVE entry is refused, at entry checks and at the broker-order chokepoint (exits of LIVE positions always run)",
    "self_signup": "Public registration (off: invite-only)",
    "news_feed": "Live news feed from public sources (unverified items, shared ingest, tenant-key classification)",
    "telegram_inbound": "Telegram commands and approve/reject buttons from whitelisted chats (PAPER + reduce/pause only)",
    "market_thesis": "Per-symbol market thesis with scenarios and a shadow-only size multiplier (never applied)",
    # Colour order v2 (owner, 23 Oct; docs/design/CHART_COLOUR_REVIEW.md "Colour v2"): the visible, purposeful colour
    # proposal on the v2 pages - tinted Settings icons, the option chain's call / put tints and OI bars, the P&L tint and
    # index sparklines on Today, Long / Short chips, tinted navigation and the layered dark surfaces. Needs ui_v2. OFF
    # (the default, until the owner approves the comparison page): every v2 page looks exactly as before. Layout only -
    # places no orders and changes no trading behaviour.
    "colour_v2": "Colour v2: purposeful colour on the v2 pages (tinted icons, option chain tints, P&L tint, sparklines, Long / Short chips; layout only)",
    # UX-14 "Professional palette" (owner, 28 Oct; docs/owner-orders/ATP_ORDER_UX14.md): the colour v3 token set - neutral
    # surfaces, one accent, semantic colours only for meaning, no dot backdrop. Needs ui_v2 + colour_v2. ON by default
    # (owner, 28 Oct: "Keep Default on always"); the flag stays so it can be turned off. Layout only - places no orders and
    # changes no trading behaviour.
    "colour_v3": "Colour v3: the professional palette on the v2 pages (neutral surfaces, one accent, meaning colours; layout only)",
    # N2-5 (P1 spec 1.5, docs/design/N2_P1FGH.md): the market context panel - regime (Dow structure of the NIFTY 50 on
    # daily and weekly bars), breadth, India VIX with its 1-year rank, FII / DII (seam, off until a source is set),
    # global cues and this week's events, each tile with its source and as-of and NA on its own failure. Shared data
    # only (plus the organisation's own events). OFF: /api/context/panel answers 404.
    "context_panel": "Market context panel: regime, breadth, India VIX and its rank, FII / DII, global cues and this week's events (information only)",
    "options_builder": "Options Strategy Builder: payoff, T+0 model, PoP and strike suggestions (research only, places no orders)",
    "options_builder_saved": "Options Builder: save strategies and load them again, shared within the organisation (research data only)",
    # P0.8-D compliance switches, OFF until the operator has the SEBI RA/IA position cleared.
    "marketplace_ai_listings": "Allow AI-originated strategies (AI drafts, strategist adoptions) to be listed on the marketplace",
    "thesis_stock_targets": "Show price targets and a confidence % in the thesis of a single stock (indices always show them)",
    # S1d (ADR-0021): the ScreenQL screener API (validate, saved screens, runs on server data). OFF: the scanner is unchanged.
    "screener_v2": "Screener v2: ScreenQL validation, saved screens and runs on the organisation's broker data",
    "screener_intrabar": "Intrabar alerts: rules may fire on the bar still forming (at most once per bar); bar-close stays the default",
    # U2 remaining blocks (SCREENER_SPEC §3 builder; Phase 0: the blocks the shipped screens use): the formula block
    # (ScreenQL text with offsets and arithmetic, edited in place) and "Open" for Legends and breakout screens in the
    # builder through POST /api/screener/stages. OFF: /stages answers 503, the builder offers no formula block and
    # those screens' Open stays disabled. Research only - places no orders.
    "screener_builder_u2": "Screener builder: formula blocks and opening Legends / breakout screens in the builder (research only)",
    # H-C2 (ADR-0019): the Copilot agent (typed read tools, bounded loop). OFF: the single-shot Copilot is unchanged.
    "ai_agent": "Copilot agent: the AI reads typed, read-only tools (market memory, news, positions, P&L, risk limits) before answering",
    # H-C3 (spec C3): the strategy research loop - AI drafts backtested on server bars, every trial in a ledger, a
    # deflated report. Nothing deploys. OFF until the operator turns it on.
    "ai_research": "Strategy research loop: AI drafts are backtested in-sample on server bars, recorded as trials, and reported deflated",
    # Settings redesign A (docs/design/SETTINGS_REDESIGN_REVIEW.md R2, SR-1; needs `ui_v2`): one AI key for every
    # user-started AI feature - the Connect AI panel (paste, detect, consent, save, test) and app/ai/resolve.py (the
    # user's own key, else the organisation's, else the rules / `ai_not_connected`). OFF: every AI call and page behaves
    # exactly as before and /api/ai/byok/connect* answers 404. Background jobs stay on the organisation's key. No orders.
    "ai_one_key": "One AI key for every AI feature: the Connect AI panel and the user's own key first for Copilot, chart analysis and the other AI tools",
    # M72 PR-1b (M72Q-1; needs `ui_v2`; app/ai/platform_key.py): the operator's platform AI key, kept on the host and never in
    # the repository, answers a user-started AI call when neither the user's own key nor the organisation's own key is
    # there - inside the plan's monthly platform budget and the per-user daily cap the owner sets in Admin (AiAlgoDesk chooses
    # no number: either Not set = the rules answer). A cap reached is a hard stop, then the rules. OFF: exactly today's
    # providers. Owner default: ON for the owner's organisation only (allow-list). The AI never places, blocks or changes orders.
    # M72 PR-1c (CP-1; needs `ai_copilot` + `ui_v2`; app/ai/chat_routes.py, app/ai/agent.py): the Copilot chat asks the AI
    # planner first when an AI with tool use is ready - it reads the user's own data with typed read tools and computes with
    # calc tools - and answers from AiAlgoDesk's rules when the AI is down or its answer fails the checks. OFF: exactly today's
    # chat (rules first, AI wording). Read tools and guarded proposals only; never an order (ADR-0006).
    "copilot_agent": "Copilot planner: the AI reads your own data with read-only tools before answering; AiAlgoDesk's rules answer when the AI is down",
    # M72 PR-7 (CP-7; needs `ui_v2`; app/ai/watch.py): the Copilot watch - short information cards about the user's OWN
    # positions, short strikes and watchlists, each type opt-in with his own number (Settings > Alerts), in the app and on
    # his own Telegram; each card has "Ask why". No proposal, nothing closed or blocked (ADR-0004, ADR-0006). OFF: nothing
    # is evaluated or sent and /api/copilot-watch/* answers 404.
    # M72 PR-9 (CP-9, M72Q-4; needs `ai_copilot` + `ui_v2`; frontend src/copilot/ticket): under a Copilot answer to a
    # message that names a contract, a card that PREPARES the one order ticket with only what the user typed (contract,
    # side, lots, limit price, stop-loss; his saved Trade settings as the ticket applies them); he reviews and presses
    # Place himself. The server is unchanged (the ticket's own preview / place routes). OFF: no card. The owner's order
    # says default ON; it ships OFF until he turns it on.
    # M72 PR-10 (CP-10, M72Q-2; needs `ai_copilot` + `ui_v2`; app/ai/languages.py): the Copilot planner answers in the
    # user's own language (English / Marathi / Hindi, his Settings > AI choice; numbers and symbols unchanged, the Marathi /
    # Hindi advice and order phrases refused) and the Copilot shows the browser's speech input when he turns it on. The
    # interface, the rule answers and every other AI surface stay English; the strategy interview is untouched. OFF: English only.
    # M72 PR-11 (CP-11; needs `ai_copilot` + `ui_v2`; app/ai/memory.py): what the Copilot remembers about the user - his
    # instruments, timeframes and style, saved by him in Settings > AI (AiAlgoDesk suggests from his own lists, trades and
    # questions) - given to the planner for his own questions only; deleted with "Delete my Copilot conversation". Never
    # read across users, by an order path or a bot. OFF: nothing is read and /api/copilot-memory answers 404.
    "copilot_memory": "Copilot memory: the instruments, timeframes and style you save, used for your own questions",
    "copilot_languages": "Copilot answers in Marathi or Hindi (the user's choice) and voice input in the Copilot box",
    "copilot_ticket": "Copilot ticket preparation: the order ticket opens filled with only what you typed; you review and place it yourself",
    "copilot_watch": "Copilot watch: opt-in cards when your own positions, short strikes or watchlists change, with Ask why",
    "ai_platform_key": "Platform AI key: AI answers without a key of the user's own, inside the plan's AI budget and the per-user daily cap set in Admin",
    # AUD-T7 (owner audit 28 Oct; app/trading/cost_meter.py; needs `ui_v2`): the cost-of-trading meter on My trades - the
    # user's own closed trades' charges against the gross P&L, this financial year and this month, PAPER and LIVE apart,
    # contract-note charges first. Read-only. OFF: GET /api/trades/cost-meter answers 404 and the card is hidden.
    "cost_meter": "Cost of trading: your own closed trades' charges against gross P&L, this year and this month (read-only)",
    # Owner 14 Nov "Ho" (app/me/broker_book.py; needs `ui_v2`): "From your broker" - his own broker's positions, holdings
    # and today's orders as read-only lists on Positions / Portfolio / Orders, through the broker rate budget, cached
    # briefly; a refusal is a plain sentence. OFF: GET /api/me/broker-book answers 404 and the pages show nothing new.
    # Places, blocks or changes no order.
    "broker_book": "From your broker: your own broker's positions, holdings and today's orders as read-only lists",
    # Master Order 4 slice 1 (app/rhythm; needs `ui_v2`): the daily rhythm - the pre-market brief, the mid-session pulse,
    # the closing wrap and the weekly review as a card on the Dashboard, and on the user's own Telegram when the user
    # turns it on (Settings > Alerts, OFF by default). Built from the user's own data and the market data AiAlgoDesk holds;
    # structure words only, no buy / sell / target / stop wording. OFF: /api/rhythm/* answers 404 and nothing is sent.
    "daily_rhythm": "Daily rhythm: the pre-market brief, mid-session pulse, closing wrap and weekly review on the Dashboard and, by choice, on Telegram",
    # TM Part 1 (docs/design/DATA_HUB.md; app/market_data/hub.py): the data hub - one session and one market-data
    # stream per broker connection, shared by every consumer of that connection (charts, chain, watchlists, alerts, the
    # paper engine), kept to the connection's own keys (never another user's or organisation's), live ticks to the
    # browser on the existing live stream, a plain "reconnecting" state and ONE renew prompt when the broker ends the
    # login. `byob_data_tier` still decides whose session a user may read. OFF: everything exactly as before.
    "data_hub": "Data hub: one live price stream per broker connection for every page, live ticks in the browser, a reconnecting state and one renew prompt",
    "smart_execution": "Smart execution for multi-leg orders: hedge legs first (shorts closed first on exit), the incomplete-order state with Complete the rest / Close the filled legs, freeze-limit slicing, the margin with the hedge benefit and the free balance after, the physical-settlement warning for stock F&O",
    # AUD-T8 (owner audit 28 Oct; app/observability/status_history.py): uptime per market session (NSE, MCX, CDS, crypto)
    # from the worker's own samples, the published SLO targets on the public /status page, and the in-app notice (v2 shell)
    # when the engine has not checked in or market data is late while a market is open. OFF: GET /api/status/sessions
    # answers 404, the page shows no sessions block and no notice is shown. The sampler writes either way. Read-only.
    "status_page": "Reliability: uptime per market session and the SLO targets on the status page, and an in-app notice when the platform is degraded",
    # TERM-2 step 4 (docs/owner-orders/ATP_ORDER_TERM2.md; needs `ui_v2` + `terminal`), each PAPER first and OFF by default:
    # R4 the margin pair in the basket (required from the broker's basket margin call through the user's own session where
    # the adapter has one, else AiAlgoDesk's labelled estimate; available = the Terminal status funds), re-read on every lot change.
    # M76 MP-1 / MP-2 (docs/owner-orders/ATP_ORDER_M76.md + amendment; needs `ui_v2`): ONE compact check card on the order
    # ticket and the basket - fact lines only, a switch per warning type (Settings › Trade settings › Warnings), "Don't
    # show again" and "Edit" on each line, checks in the background within 300 ms. A warning never disables Place and
    # never touches an exit. OFF: the tickets show their checks exactly as before and POST /api/paper/fno/order/checks
    # answers 404.
    "trade_warnings": "Pre-trade check card: one compact card of fact lines on the order ticket and the basket, a switch per warning type; Place is never held back by a warning",
    "term_margin_pair": "Terminal: margin required and available in the basket, re-read on every lot change (the broker's margin where available, else a labelled estimate)",
    # R1 "Roll" on a position / group: a preview of the exit of the current legs plus the same strikes on the next weekly
    # expiry (POST /api/paper/fno/roll/preview, read only). The exit goes through the existing Exit now / group exit (never
    # blocked); the new legs go into the one basket for the user to review and place. OFF: the route answers 404.
    "term_roll": "Terminal: Roll a position or strategy to the next weekly (a preview; the exit and the new legs are two confirmed steps)",
    # R3 the distance from each short strike to the nearest stored area (the My day read, GET /api/today/my-day) on the
    # position row and the chain. Words and numbers only. OFF: no mark; the My day route keeps its own flag otherwise.
    "term_strike_area": "Terminal: distance from each short strike to the nearest area, on the position row and the chain (information only)",
    # R2 what-if: the basket's payoff also shows the combined payoff of the open PAPER positions on the same underlying and
    # expiry plus the new legs (one server calculation, POST /api/paper/fno/basket/evaluate with `with_open`). Read only.
    "term_whatif": "Terminal: what-if payoff of your open positions plus the basket's new legs (information only)",
    # TERM-CON (docs/plans/terminal-conclusion-PLAN.md): one Conclusion panel for the Terminal's symbol + expiry - the
    # chart reading, the OI banner, his own positions, orders and broker state lined up with source and time; what
    # agrees and what conflicts. Read only: places, blocks or changes no order (ADR-0004, ADR-0006). OFF: 404.
    "terminal_conclusion": "Terminal: one Conclusion panel - chart, OI, your positions, orders and broker state in one view (information only)",
    # Trading Terminal T1 (docs/owner-orders/ATP_SESSION_TRADING_TERMINAL.md, review TT-16..TT-19, TT-25; needs `ui_v2`):
    # the Terminal page at /terminal - the chart, the option chain, the order panel, positions, orders and the basket on one
    # screen as panels the user moves, resizes, opens and closes (presets and up to 10 own layouts in the prefs namespace
    # `terminal`), with a status bar (MTM, funds, the labelled margin estimate, the price feed, the mode and the kill switch
    # state; GET /api/terminal/status, the caller's own rows only). Every order goes through the existing ticket and basket
    # (one order path; PAPER in Phase 0). OFF (the default, until the owner's approval of the screenshots): no navigation
    # entry, the address says "Coming soon" and /api/terminal/* answers 404. Kept out of the trader pack (TT-25).
    "terminal": "Trading Terminal: chart, option chain, order panel, positions, orders and basket on one screen with saved layouts and a status bar (orders through the existing ticket; PAPER in Phase 0)",
    # M66 EN-1 (app/engine_provider): the signal engine of the private package (atp_private.trade_engine). Admin /
    # owner only; needs the private engine package on the server - without it the flag answers OFF whatever is stored
    # (engine_missing_flags). OFF by default, not in the trader pack. EN-1 is the boundary only: no signal path reads this flag
    # yet to produce signals, and nothing here places, blocks or changes an order (PAPER only).
    "trade_engine": "Signal engine (admin / owner only): needs the private engine package on the server; PAPER only, places no orders",
    # Owner 4 Nov (app/workers/preopen_charts.py): AiAlgoDesk's job sends the Daily / 1H / 15M pre-open charts of the engine runner's
    # symbols to the runner user's own Telegram chat, once a trading day. Admin / owner only; needs the private package.
    "preopen_charts": "Pre-open charts on Telegram (admin / owner only): Daily / 1H / 15M of the signal engine's symbols, once a trading day; places no orders",
    # SRV2 (owner 18 Nov, app/srv2bot): the owner's own Trade bot "15M SRv2" ported AS IS into the private package - the engine at
    # each 5M close, the entry with Vision / Telegram approval, Trade's own PAPER positions and exits in the bot's own store. Owner
    # only (his own method); needs the private package. OFF by default, not in the trader pack. AiAlgoDesk orders untouched; PAPER.
    "srv2_bot": "The owner's 15M SRv2 bot (owner only): needs the private package; PAPER in its own store, places no AiAlgoDesk orders",
    # AMW-BOT B2 (owner 2 Dec, "default active on paper mode, default on"; app/workers/amw_a1_bot.py): the AMW A1 engine of the private
    # package as a second engine on the closed-bar runner (NIFTY / BANKNIFTY), its signals in the signals feed, and its PAPER
    # entries through the existing order pipeline and every gate (kill switch, risk, approval-only, the PAPER-only lock).
    # The owner's organisation only; ON by default (the owner's order). Needs the private package. Never seeds or switches LIVE.
    "amw_a1_bot": "AMW A1 bot (the owner's organisation): signals on NIFTY / BANKNIFTY and PAPER entries from your own settings; needs the private package",
    # AMW-BOT Q1: the same bot for USER organisations - OFF until the owner turns it on (signals-not-advice / legal review first).
    "amw_a1_bot_users": "AMW A1 bot for user organisations (needs amw_a1_bot): PAPER only; off until the owner decides",
    # VISION LIVE (owner order "vision live first"; app/amw_vision/live.py): the AMW A1 vision analyst on the owner's own
    # Telegram chat - a FULL read after the close, a code-only watcher on NIFTY and CHECK reads on its events. The owner's
    # organisation only (allow-list it; OFF for everyone else); information only, places / blocks / changes no order.
    "amw_vision": "AMW vision analyst on the owner's Telegram (owner only): plan after the close, watcher events, CHECK reads; information only, places no orders",
    # OPT-FIT P2 (owner orders OPT-FIT v2 + 16; app/option_fit/panel.py): option structures fitted to the vision reading in
    # the Conclusion panel - the owner's organisation only; read only (no order). OFF until the owner decides.
    "option_fit": "Option structures in the Conclusion panel (the owner's organisation): fitted to the vision reading and your settings; places no orders",
    # Master Order 4 slice 3 (app/growth; needs `ui_v2`): the plan page with a usage meter (what the user's plan includes
    # and how much of it he used, from the existing limits and counters), the "my discipline this week" share card (his
    # own discipline facts only: no security names, no prices, no call words) and the admin Business view's activation
    # events (read-only). OFF: /api/growth/* and /api/admin/console/activation answer 404 and nothing new is shown. No
    # price, trial, reminder or referral is built; nothing places an order.
    "growth_v2": "Plans and growth: the plan page with a usage meter, the discipline share card and the admin activation events (read-only)",
    # AUD-G2.5 (owner audit 28 Oct; app/alerts/signed_webhooks.py; needs `ui_v2`): each member adds his own https webhooks
    # in Settings › Alerts (up to ALERT_WEBHOOKS_MAX_PER_USER); every POST is signed (HMAC-SHA256 of the raw body with a
    # secret made by the server, shown once, stored encrypted), goes only to a public address checked again at send time
    # (pinned, no redirects) and is retried by the outbox, then dead-lettered. OFF: /api/alert-webhooks answers 404,
    # nothing is queued for webhooks and Settings shows nothing new. Places, blocks or changes no order.
    "alert_webhooks": "Signed webhooks: each member sends his own alerts to his own https receiver (signed, retried, private addresses refused)",
    # Readiness C13 (app/learn, app/growth): learning and growth, each OFF by default.
    # `learn`: the Learn page (short lessons on structure reading, risk, paper practice and how AiAlgoDesk works; the glossary;
    # the video links the operator sets). Education only, guarded content. OFF: GET /api/learn answers 404, no Learn entry.
    "learn": "Learn: short lessons in plain English, the glossary and the operator's video links (education only)",
    # `marketing_site`: the public Features / How it works / About pages for the front page (read globally - a visitor
    # has no organisation). OFF: GET /api/site/pages answers 404 and the sign-in screen links none of them.
    "marketing_site": "Public marketing pages: Features, How it works and About on the front page (no claims, no prices)",
    # M95 PR-5 (app/guest_demo): "Look inside without login" - one stored past market day of NIFTY 50 and BANK NIFTY (at
    # least 90 days old, every price shown as a distance), built by the operator's command; read globally (a visitor has
    # no organisation). OFF: GET /api/guest-demo answers 404 and the sign-in screen shows no link. No broker or AI call.
    "guest_demo": "Look inside without login: one past market day of NIFTY 50 and BANK NIFTY, read-only, no prices (public)",
    # `onboarding_emails`: the first-week e-mails (connect your broker, start a trading bot, review your first signal),
    # once each, with an unsubscribe link; nothing is sent without PLATFORM_SMTP_* and PUBLIC_BASE_URL. Places nothing.
    "onboarding_emails": "First-week e-mails: connect your broker, start your first trading bot, review your first signal (each once, with unsubscribe)",
    # `referrals`: each person's own invite link and the new account's one claim; the reward is only described (C11 owns
    # granting it). Nothing touches the marketplace. OFF: /api/growth/referral* answer 404 and no invite card shows.
    "referrals": "Invite a friend: your own invite link, and how many people joined through it (no reward is granted automatically)",
    # PW6 (beta spec 4a, Phase 0): the closed-beta gate. ON: sign-up needs a SUPER_ADMIN-issued invite code and stops at
    # BETA_COHORT_CAP accounts. OFF: registration is exactly as before (self_signup still decides). OFF by default.
    "beta_cohort_gate": "Closed beta: sign-up needs an invite code and stops at the cohort cap (BETA_COHORT_CAP, default 500)",
    # BYOK-V1 (docs/BYOK.md): each user's own AI provider key for Vision chart review. OFF: the endpoints answer 404 and
    # the Settings section says it is not enabled. Vision only comments; it never places, blocks or changes an order.
    "vision_byok": "Vision with your own AI key: users store their own provider API key (encrypted), test it and set spend caps",
    # BYOK-V3 (docs/BYOK.md): the same Vision audit (each user's own key, comment only) for the screen alerts of rules the
    # user created and a daily after-close review of the user's own symbols. Needs `vision_byok` too. OFF: no scan-alert or
    # daily-review row is queued and no call is made; V2 proposal audits are unchanged.
    "vision_byok_v3": "Vision V3: your own AI key also reviews your scan alerts and a daily after-close chart review (comment only, never an order)",
    # PW5 (beta spec 4a): a proposal links to a pre-filled order in the user's own broker app where the broker offers
    # such a link (docs/BROKER_DATA_TERMS.md). The user confirms there; AiAlgoDesk sends nothing to the broker API.
    "broker_app_links": "\"Trade in your broker app\" links on proposals (pre-filled basket in the user's own broker app; AiAlgoDesk places no order)",
    # Z6 / P1-e (ADR-0026): journal auto-capture, behaviour tags and the weekly discipline score. OFF: no capture, the
    # /api/journal routes answer 503 and the Journal page says it is not enabled. Numbers only; it never touches an order.
    "discipline_engine": "Discipline engine: auto-journal of every trade, behaviour tags, weekly discipline score and review (numbers only)",
    # BT1 (beta spec §2/§4a, Phase 0): live data only through each user's own broker session at a broker whose data terms
    # are confirmed (docs/BROKER_DATA_TERMS.md), never pooled or shown to another user; everything else EOD; every number
    # carries its data tier. OFF: market data reads are exactly as before. Places no order.
    "byob_data_tier": "Bring-your-own-broker data tier: live data only through each user's own confirmed broker session, EOD otherwise, data-tier badges",
    # HB0 (docs/design/HB_HISTORY_BACKFILL.md): lets the operator run the R2 history import by hand (CLI). OFF: the
    # importer refuses to start. Nothing runs on a schedule; 1-minute data only ever goes to the owner's tenant.
    "history_import": "History import from the R2 store: daily bars into the shared lake, 1-minute bars into the owner's private store",
    # HB1 (docs/design/HB_HISTORY_BACKFILL.md): the daily NSE bhavcopy backfill (CLI), the nightly EOD fetch (worker) and
    # the admin's manual file / corporate-action / holiday uploads. OFF: all of them refuse and nothing contacts NSE.
    "history_backfill": "Daily NSE bhavcopy backfill and nightly EOD fetch into the shared lake (cash, indices, F&O futures)",
    # HB2 (docs/design/HB2_INTRADAY_HISTORY.md): the owner's 1-minute history - captured after the close and backfilled
    # through the OWNER's own broker session (read-only candle endpoints) into the owner's private store only, sharing
    # the worker's rate budget with a reserve kept for exits. OFF: the job, the CLI and the worker hook do nothing.
    "history_intraday": "Owner intraday history: 1-minute bars from the owner's own broker session into the owner's private store (read-only, places no orders)",
    # TM 9.4 (docs/design/CHAIN_HISTORY.md, TM-7): option-chain snapshots (every strike: LTP, OI, IV, Greeks; spot; time)
    # recorded at a fixed interval in market hours through the OWNER's own broker session into the owner's private store,
    # on the worker's rate budget with a reserve kept for exits. OFF: nothing is recorded and the read API answers 404.
    "chain_history": "Owner chain history: option-chain snapshots from the owner's own broker session into the owner's private store (read-only, places no orders)",
    # M71 PL-3 (owner order M71): every switched feature (the Screener, backtests) reads its bars store-first - Daily /
    # Weekly from the NSE files with zero broker calls, intraday from the reader's own stored bars plus only the newest
    # missing bars through his own session (app/market_store). OFF: every feature reads exactly as before.
    "market_store_reads": "Store-first bars: Daily / Weekly from the NSE files and the newest bars only from your own broker (Screener, backtests)",
    # Z3 / BT2 (beta spec, Phase 0): every automatic entry (deployments, TradingView webhooks, public API signals) becomes
    # an ENTRY proposal (Approve / Reject / Snooze); Approve places a PAPER order at a re-quoted price. Target exits ask
    # "Exit now?"; protective exits (stop, time stop, square-off, kill switch) stay automatic (ADR-0004). OFF: unchanged.
    "approval_only_entries": "Approval-only entries: automatic entries become proposals; Approve places a PAPER order at a re-quoted price",
    # Z3-b / BT3: each user's own PAPER account (starting capital, balance, P&L after charges, positions, journal), the
    # progression ladder card (PAPER stage only in Phase 0) and the Telegram /status /pause /resume /paper commands.
    "paper_account": "Per-user PAPER account, progression ladder card and Telegram /status /pause /resume /paper",
    # Z5 / P1-d (P1 spec 1.1, 1.2, 2.2): the plan-before-trade PAPER ticket (a plan, a checklist, quantity sized from the
    # user's risk cap, a logged and counted override, the cost line), the per-user daily loss lockout (new PAPER entries
    # only; exits are never locked) and the short-strike breach chance on proposal cards. OFF: nothing changes.
    "risk_by_default": "Plan-before-trade PAPER ticket, per-user risk cap sizing with logged overrides, daily loss lockout (exits allowed) and cost line",
    # Z5 (Trade port): India VIX gate - a spike against the previous close pauses new bullish index entries for the day;
    # a high VIX level cuts the risk per trade. Exits are never gated. OFF: nothing changes.
    "vix_gate": "India VIX gate: a VIX spike pauses new bullish index entries for the day, a high VIX cuts the size (exits never gated)",
    # U9 TX1 (docs/specs/ATP_SCREENER_TAXONOMY_ADDENDUM.md): the screen library taxonomy (method x setup) and the gallery
    # (method rail, setup chips) on the Screener page. OFF: /api/screener/taxonomy answers 503 and the page is unchanged.
    # Files screens only - never ranks or recommends one.
    "screener_gallery": "Screen gallery: browse pre-built screens by method and setup type on the Screener page (research only)",
    # Z10-d (G4, docs/PERFORMANCE.md): screener runs and bar-close alert rules evaluate the symbols that share a bar index
    # together (app/screener/panel.py) - the same matches, computed once over the universe. OFF: per symbol, as before.
    "screener_vectorized": "Vectorised screens: screener runs and bar-close alerts evaluate the whole universe at once (same matches, less time)",
    # AMW-3 (docs/design/AMW_PORT.md): the ScreenQL functions ported from the AMW screener's predicates - StDev,
    # RsiDivergence, SwingLabel, TimeOfDay, the v2 candles (strong body, gap reversal) in Pattern and the next-bar
    # confirmation status on Pattern / PatternBullish / PatternBearish. OFF: hidden from the registry, refused in screens,
    # studies and alert rules (an active rule pauses with the reason). A confirmation status, RsiDivergence and
    # SwingLabel fire on bar close only (intrabar rules refused); places no orders.
    "screenql_amw_functions": "AMW screener functions in ScreenQL: StDev, RSI divergence, swing labels, time of day, strong-body and gap-reversal candles, next-bar candle confirmation (research only, places no orders)",
    # Handover 11c-1 (AMW-20 first slice, docs/design/PINE_SUBSET.md): the Pine Script subset - pasted Pine translated to
    # ScreenQL signal conditions with line-numbered diagnostics, and "Run as screen" through the Screener's own run path.
    # The Pine text is parsed, never executed (a host mode: no runner, ADR-0027). OFF: /api/lab/pine/* answers 404 and the
    # Screener shows no Pine button. Places no orders.
    "strategy_lab_pine": "Pine Script subset: paste a TradingView Pine script, see what translates, and run its signal condition as a screen (never executed; places no orders)",
    # Handover 11l (docs/OPEN_QUESTIONS.md LAB-11..): the one signal language (app/signals/language.py) on the texts users
    # read - the Signals inbox's "why" lines, scan alert / Telegram texts, the brief's day headline and the Copilot
    # teacher's "on your chart" lines: structure words, no buy / sell / target / stop wording, no single price (the
    # user's own area as a range only). OFF: every one of these texts is exactly as before. Text only - places no orders.
    "signal_language_v2": "Signal language v2: structure words only on signals, alerts, the brief and the teacher (no buy / sell / target / stop wording, no single prices)",
    # Idea library slice 1 (owner order ATP_SESSION_IDEA_LIBRARY.md, T1-T8): the Ideas page (v2 shell) - generic method
    # ideas as white-box cards (plain words, structure words, the user's own settings, honest provenance; education, no
    # performance claims) with "Try as a scan" built from the ScreenQL registry. OFF: /api/ideas answers 404 and the page
    # and its navigation entry are hidden. Places no orders.
    "idea_library": "Idea library: well-known chart-reading methods as plain-words cards, each with a ready scan to try (education only, places no orders)",
    # Z10-b (G5, docs/design/Z10_LAUNCH_HARDENING.md): stale data -> zero alerts. The bar-close engine, the rule flush and
    # the dispatcher hold back a screen / instrument alert whose bars are no longer current. Trade, exit, risk and
    # system notifications are never held back. OFF: unchanged.
    "alerts_stale_guard": "Stale-data guard for alerts: no screen or instrument alert is recorded or sent on market data that is no longer current",
    # Z10-b: outbox reliability - a worker claims a delivery with a lease before sending, one idempotency key per
    # delivery, a DEAD state after the last attempt, operator replay of dead letters. OFF: the outbox is unchanged.
    "alerts_reliable_outbox": "Reliable alert outbox: claimed deliveries (never sent twice by two workers), idempotency keys, dead letters and replay",
    # Z10-f (docs/design/Z10_LAUNCH_HARDENING.md): the how-to support bot over the help and legal pages. No tools (reads
    # no positions, touches no order), refuses advice, hands low-confidence questions to the feedback form. OFF: 404.
    "support_bot": "Support bot: how-to answers from the help and legal pages (no advice, no account data, no orders)",
    # C12 (docs/design/READINESS_REVIEW.md): the Help centre (searchable, from the help pages, the glossary and the page
    # tours) under Settings > Help & tips, "Report a problem" with its context capture into the feedback inbox, and the
    # support WhatsApp / e-mail link while the market is open. Needs ui_v2. OFF: the routes answer 404, nothing shows.
    "help_centre": "Help centre, Report a problem and the support contact link (needs ui_v2)",
    # Z10-f: the public legal pages (Privacy notice, Terms of use, Risk disclosure), the acceptance box on sign-up and
    # team join, and the acceptance banner. OFF: the routes answer 404 and sign-up is unchanged. Refused while a document
    # still has an open [PLACEHOLDER] unless the operator overrides (`override_open_placeholders`).
    "legal_pages": "Legal pages (Privacy notice, Terms of use, Risk disclosure), acceptance at sign-up and the acceptance banner",
    # U6 BK1 (docs/specs/ATP_BREAKOUT_SCREENERS_ADDENDUM.md): the breakout screens (B1/B2/B4/B7/B13/B14), the quality
    # overlay and the style / timeframe selector in the screener. OFF: the breakout functions are hidden and refused.
    # Research only - matches, never orders.
    "screener_breakouts": "Breakout screens: range, swing, NR7, 52-week, ATR and volume breakouts with a quality grade (research only, places no orders)",
    # U6 BK3 (spec §8 BK3): the VCP breakout + Watchlist (B3) and the indicator breakouts - Donchian (B10), Bollinger / TTM
    # squeeze (B11), moving average (B12), RSI / ADX regime (B15). Needs `screener_breakouts` too. OFF: their ScreenQL
    # functions are hidden and refused, their templates and screens are left out of the catalog and the run, and alert
    # rules using them pause. Research only - matches, never orders.
    "screener_breakouts_bk3": "Breakout screens, set 2: VCP breakout and watchlist, Donchian, Bollinger / TTM squeeze, moving-average and RSI / ADX regime breakouts (needs screener_breakouts; research only, places no orders)",
    # U6 BK4 (spec §8 BK4): trendline / channel (B5), flag / pennant / triangle (B6), gap (B8) and retest (B9) breakouts.
    # Needs `screener_breakouts` too. OFF: their ScreenQL functions are hidden and refused, their templates and screens are
    # left out of the catalog and the run, and alert rules using them pause. Research only - matches, never orders.
    "screener_breakouts_bk4": "Breakout screens, set 3: trendline / channel, flag / pennant / triangle, gap-and-go and retest breakouts (needs screener_breakouts; research only, places no orders)",
    # M94 (docs/design/M94_INTRADAY_PACK.md): the intraday pack - PR-1 the ScreenQL session functions (SessionHigh /
    # SessionLow / SessionVolume / SessionCount, PreOpenHigh / PreOpenLow / PreOpenVolume) and PatternBreakout's named flag /
    # pennant arguments; later the intraday scanners, templates and risk tools. Needs `screener_breakouts` too. OFF: the
    # functions and arguments are hidden and refused, and alert rules using them pause. Signals only - places no orders.
    "intraday_pack": "Intraday pack: session high / low / volume so far, bars counted in the session, the pre-open levels and named flag settings in screens (needs screener_breakouts; signals only, places no orders)",
    # M97 (docs/design/M97_SUPPLY_DEMAND.md): the Supply & Demand pack - PR-1 a generic zone detector (DBR / RBR / RBD /
    # DBD, proximal / distal lines, Fresh / Tested / Violated, app/price_action/sd_zones.py) and its ScreenQL functions
    # (SDZoneDistancePct, SDZoneEnter, SDZoneFormed, SDZoneViolated, SDZoneEdge); later the scanners, templates, chart
    # layer, presets and Copilot facts. OFF: the functions are hidden and refused, and alert rules using them pause.
    # Signals only - places no orders.
    "sd_pack": "Supply & Demand pack: demand and supply zones (DBR / RBR / RBD / DBD) with their proximal / distal lines and Fresh / Tested / Violated states in screens (signals only, places no orders)",
    # M99 B1-a: the per-bar classifier (app/price_action/bar_class.py) - relative range, spread class, close position,
    # bar direction and volume class as ScreenQL functions (RelRange, SpreadClass, ClosePosition, BarDirection,
    # VolumeClass); later the M99 scanners and templates built on them. OFF: the functions are hidden and refused, and
    # alert rules using them pause. Signals only - places no orders.
    # M99 P3: the volume spread pack (app/price_action/vsa.py) - the ScreenQL function VSA(...) with thirteen bar readings
    # (no demand / supply, test, failed test, up-thrust, reverse up-thrust, stopping volume, selling / buying climax,
    # shake-out, falling pressure, absorption, effort vs result), the "Volume spread" library screens, the chart layer
    # with "Why?" and the J templates. OFF: hidden and refused, alert rules pause. Signals only - places no orders.
    # M99 P4: the Wyckoff pack (app/price_action/wyckoff.py) - the ScreenQL functions Wyckoff(...) / WyckoffLevel(...): a
    # trading-range reader (climax, automatic reaction, secondary test, Phase A-E, spring / upthrust after distribution
    # and their tests, signs of strength / weakness and the back-up, the significant bar, the larger structure's lean),
    # the "Wyckoff" library screens, the chart layer with "Why?" and the K templates. OFF: hidden and refused, alert
    # rules pause. Signals only - places no orders.
    "wyckoff_pack": "Wyckoff pack: trading ranges read in phases A-E - climax, automatic reaction, secondary test, spring / upthrust after distribution, signs of strength / weakness and the back-up - in screens, on the chart and in templates (signals only, places no orders)",
    "vsa_pack": "Volume spread pack: bar readings from spread, volume and close (no demand, no supply, test, climaxes, up-thrust and more) in screens, on the chart and in templates (signals only, places no orders)",
    # M99 P6: the price-action pattern pack (app/price_action/pa_pack.py) - the ScreenQL functions PricePattern(...) /
    # PricePatternLevel(...) (the four extreme types, missing link, pullback after an acceleration, trigger candle at a
    # level, inside / outside bar, hammer, two-bar reversal, head and shoulders, cup and handle), the "Price patterns"
    # library screens, the chart layer with "Why?", the optional indicator evidence rows (off) and the M templates. OFF:
    # hidden and refused, alert rules pause. Signals only - places no orders.
    "pa_pack": "Price patterns pack: swing extremes (fault, double, trap, climax), missing link, pullback after an acceleration, trigger candles, candles, head and shoulders, cup and handle in screens, on the chart and in templates (signals only, places no orders)",
    "m99_primitives": "Shared building blocks for screens: bar classes, structure, Fibonacci levels and price clusters (signals only, places no orders)",
    # U6 BK5 (spec §6): breakout screen fitness - a nightly pass computes, for every daily / weekly breakout template, the
    # forward returns and failed-break rate of its past matches on the SHARED lake's daily bars (by grade, timeframe and
    # volatility regime; small samples marked). Needs `screener_breakouts` too. OFF: the job does not run and the endpoint
    # answers 503. Informational - describes past matches, never recommends one, places no orders.
    "screener_breakouts_fitness": "Breakout screen fitness: what followed each breakout template's past matches on shared daily data, by grade, timeframe and volatility regime (informational, places no orders)",
    # U8 EV1 + EV2 (docs/specs/ATP_SCREEN_EVIDENCE_CHARTS_ADDENDUM.md): evidence packs stored with screen runs and alert
    # events, "Show on chart" with the verify strip, and the evidence image on Telegram (the user's own linked chat).
    # OFF: no pack is built or stored, the evidence endpoints answer 404 and alerts go out as text only. Informational.
    # U8 EV3 (docs/design/EVIDENCE_CHARTS.md): on top of `evidence_charts` - option-chain conditions draw the chain's OI
    # walls / max pain, every pack carries the multi-timeframe trend strip, and a pack can be replayed bar by bar from the
    # shared lake. OFF: packs as before, the replay route answers 404. Informational only.
    "evidence_context": "Evidence context: option-chain OI walls on evidence charts, the W / D / 1H trend strip and bar-by-bar replay (informational, places no orders)",
    "evidence_charts": "Evidence charts: each screen match drawn with only the screen's own conditions, a verify strip with the engine's numbers, and the image on Telegram (informational, places no orders)",
    # Z10-e (G7): the public read-only status page (/status, GET /api/status): API, worker, data feed, alerts outbox lag
    # and the incident banner, from the existing health probes. No tenant data, no internal detail. OFF: /api/status
    # answers 404 and the page says it is not enabled.
    "public_status_page": "Public status page: API, worker, data feed, alert delivery and incidents at /status (no login, no tenant data)",
    # M99 B1 (owner order M99): the shared primitives the M99 packs build on - bar classifier, Fibonacci, clusters and
    # structure (per-bar BOS / CHoCH and the trend-or-range regime in ScreenQL). Signals only, places no orders. OFF: the
    # functions are hidden and refused.
    # M99 P7 (app/risk_engine/risk_options.py): the trader's own risk and management options - keep the daily loss lock
    # all day, a smaller size after losses in a row, a scale-out at his own level, a flag on a position that is not
    # moving (information only) and the journal's drawdown / streak / breach numbers. Each option is his own switch, OFF
    # until he turns it on; exits are never checked. OFF: none of them is shown or read.
    "risk_options": "Risk options: daily loss lock all day, smaller size after losses in a row, scale-out, not-moving flag, journal discipline numbers (each the user's own switch; exits never checked)",
    # Z7a-2 (docs/specs/ATP_MARKET_ZONES_PORT.md): the nightly market-zones job - demand / supply, order blocks, S/R and
    # gaps with their lifecycle and level memory, computed from the shared lake bars and stored as-of. Reference data only.
    # Z7a-3: also the chart layer (<= 6 bands) and the ScreenQL zone functions (NearZone, ZoneRole, ZoneState,
    # ZoneStrength). OFF: the layer answers 503, the functions are hidden and refused, zone alert rules pause.
    # AI-TA (owner order 24 Dec, docs/design/AI_TA_AUDIT.md): the Copilot as a technical analyst - the planner's
    # technical-analysis snapshot tool (get_ta_snapshot: structure, S/R, trend lines, legs, liquidity, candles, RSI and
    # divergence, volume - all from AiAlgoDesk's own readers) and the analyst method in its prompt. Information only, places no
    # orders. OFF: the tool is not offered and the prompt is as before.
    "ai_analyst": "AI analyst: the Copilot reads charts as a technical analyst (top-down structure, areas, trend lines, candles, RSI divergence, volume; information only, places no orders)",
    "market_zones": "Market zones: nightly demand / supply, order-block, S/R and gap zones with lifecycle and level memory, the chart layer and the ScreenQL zone functions (read-only, places no orders)",
    # MO4 slice 2 (ATP_SESSION_GROWTH_MASTER.md PART 2 items 4 and 6; needs `ui_v2`): the Sector & index view at /markets
    # (every index and sector of the system watchlists with its day / week / month move, breadth, strongest and weakest
    # stocks and the move against the NIFTY 50, from the shared end-of-day history; app/markets) and the Option chain
    # page's "What the chain shows" summary (app/option_chain/dish.py). OFF: /api/markets/* answers 404, the page is not
    # in the navigation and the option chain shows no summary. Information only, places no orders.
    "markets_view": "Sector & index view (index and sector moves, breadth, strongest and weakest stocks) and the option chain's plain-words summary (information only)",
    # B8 (readiness, docs/design/MOBILE_PUSH.md): phone notifications to the Android app (FCM) for signals, approvals,
    # exits and renew reminders, each opening its screen. OFF: the device routes answer 404 (X-Feature-Disabled) and no
    # phone delivery is queued. Also needs the server's FCM key (FCM_SERVICE_ACCOUNT_JSON_BASE64). Places no orders.
    # ADR-0028 (owner approved 24 Dec): sign-in from the Android app. A KILL SWITCH, read for the user's own organisation:
    # OFF refuses every app sign-in AND every app refresh with 403 native_app_signin_disabled (the token is kept, nothing
    # rotates). Needs NATIVE_APP_ORIGINS on the server; with that empty no request is ever an app request.
    "native_app_signin": "Sign-in from the Android app (app sessions: short, capped, shown in your session list)",
    "mobile_push": "Phone notifications in the Android app (signals, approvals, exits, renew reminders), each opening its screen",
    # M45 MA-1 (docs/design/M45_MULTI_ACCOUNT.md): the user's own broker accounts as Primary / Secondary (one Primary per
    # user across brokers, optional Secondary groups) and simulated PAPER accounts. OFF: /api/accounts/mine answers 404
    # (X-Feature-Disabled). MA-1 is the registry only: nothing here routes, sizes or places an order.
    "multi_account": "Multi-account (M45): your own broker accounts as Primary / Secondary with groups, and simulated paper accounts (registry only; places no orders)",
    # AUD-T1 (owner audit 28 Oct): "My day in one card" on Today - each open position's nearest area, expiry in sessions,
    # what changed since the previous session and a chip from the user's own stop. Read-only. OFF: GET /api/today/my-day
    # answers 404 and the card is hidden.
    "my_day_card": "My day: one card on Today with each open position's nearest area, expiry and a chip from your own stop (information only)",
    # U7 LG1 (docs/specs/ATP_LEGENDS_SCREENS_ADDENDUM.md): the Legends cards - publicly described methods with a screen
    # modelled on each. OFF: /api/screener/legends answers 503 and the Legends screens are hidden from the taxonomy.
    # Educational only - never a recommendation, never an endorsement.
    "screener_legends": "Legends: cards on publicly described trading methods, each with an editable screen (educational only)",
    # U5 D3a: the result board's heatmap (by sector, sized by market cap) and chart-grid views, with POST
    # /api/screener/board/context (company reference data + shared daily closes). OFF: the table view only (404).
    "screener_board_views": "Screener result views: heatmap by sector and a chart grid of the matched symbols (research only, places no orders)",
    # N1 X2: Auto PAPER from scans. OFF (the default, and while the owner has not decided N1-3): an AUTO_PAPER template
    # stays a proposal. ON: a template its owner armed places one PAPER order per confirmed setup (approval-only mode
    # off, within the scan limits, re-quoted) - PAPER only, never a broker order. Only the platform operator sets it.
    "scan_auto_paper": "Auto PAPER from armed scan templates (N1 X2): a confirmed setup is placed as a PAPER order without a proposal (approval-only mode off; PAPER only, never a broker order)",
    # U7 LG2: the second slice of Legends cards (trend, pullback and intraday methods; data/legends.json `slice: lg2`), on
    # top of screener_legends. OFF: the LG2 cards are left out of /api/screener/legends and their screens out of the
    # taxonomy. Educational only - never a recommendation, never an endorsement; places no orders.
    "screener_legends_lg2": "Legends LG2: more cards on publicly described trading methods, each with an editable screen (educational only, places no orders)",
    # U7 LG3: the point-in-time fundamentals functions in ScreenQL (EPSGrowthYoY, SalesGrowthYoY, EarningsYield,
    # ReturnOnCapital, GrahamNumber, NCAVPerShare) - the reported figures as known by each bar's close, never a later
    # restatement. OFF: the registry hides them and a screen using one is refused with the reason.
    "screener_fundamentals": "Fundamentals in screens: point-in-time reported figures (growth, earnings yield, return on capital, Graham number, NCAV) - research only, places no orders",
    # U7 LG3: the third slice of Legends cards (Graham, Greenblatt, O'Neil; `slice: lg3`), on top of screener_legends.
    "screener_legends_lg3": "Legends LG3: value and growth cards on publicly described methods (needs screener_fundamentals to run; educational only, places no orders)",
    "scan_then": "Scan Then (N1 U4 X1): after a scan alert matches, the level gate watches the symbol at its market zones and a confirmed setup is sent as a notification or a PAPER entry proposal (never an order; needs execution_core)",
    # CH5 (docs/design/CHARTING.md): the multi-chart workspace - 1/2/4/6/8 charts, symbol / interval / crosshair link
    # groups, saved layouts per user, keyboard shortcuts, chart types. OFF: /api/charts/layouts answers 503 and the
    # workspace is not offered. Charts only; nothing places an order.
    "chart_workspace": "Multi-chart workspace: 1/2/4/6/8 linked charts, saved layouts, shortcuts and chart types (places no orders)",
    "execution_core": "Execution core (N1 E1): entry intents from scans are queued and routed by one policy to a notification or a PAPER entry proposal (never a broker order)",
    # N2-1 (P1 spec 1.4 / 1.5, docs/design/N2_P1FGH.md): the progression ladder's discipline-score criterion (from the Z6
    # journal, when `discipline_engine` is on too) and the user's own figures on the ladder card - expectancy, profit
    # factor, payoff ratio, a Kelly reference and a risk-of-ruin bound from their own closed PAPER trades. OFF: the ladder
    # answers exactly as before. Information only: never used for sizing, never a recommendation.
    "ladder_evidence": "Ladder evidence: the discipline-score criterion and your own figures (expectancy, profit factor, Kelly reference, risk-of-ruin bound) on the PAPER ladder card (information only)",
    # AUD-G2.2 (order ATP_ORDER_AUDIT_28OCT G2.2; app/live/routes.py; needs `ui_v2` + `data_hub`): live prices pushed
    # end to end - the live stream tells the tab it may rely on the push (its tick-age limit, heartbeat and bar settle
    # time); the charts' last price, candle refresh and the Today sparklines then follow the ticks of the user's own
    # broker connection instead of their timers (each falls back to its timer while the stream is down or a symbol has
    # no fresh tick), and the chart's "Price delayed" chip reads the age of the last tick. OFF: exactly as before.
    # Prices only - places, blocks or changes no order.
    "live_push": "Live push: charts and sparklines follow the live price stream instead of timers; the delayed chip reads the age of the last tick",
    # N2-2 (P1 spec 1.4, docs/design/N2_P1FGH.md): experience levels from the user's own PAPER record (Beginner /
    # Intermediate / Advanced) gate new futures entries (Intermediate) and naked short options (Advanced), single-leg and
    # structures; an explicit opt-out with a reason lifts one gate for that IST day, logged and counted. Exits are never
    # gated. OFF: nothing is gated and /api/paper/experience answers 404.
    "experience_levels": "Experience levels: futures and naked short option entries open with your PAPER record; a logged, counted opt-out lifts a gate for the day (exits never gated)",
    # AUD-T2 (order ATP_ORDER_AUDIT_28OCT T2): on the session before an expiry and on the expiry day, the user's own open F&O
    # positions expiring then - in / out of the money now, cash or delivery settlement with his broker's own rule (linked),
    # the next expiry and a one-tap "Add to basket" (adds a leg only, never places). OFF: GET /api/fno/expiry-checklist 404.
    "expiry_checklist": "Expiry checklist: positions expiring today or next session, in or out of the money, settlement and the broker's rule (information only, places no orders)",
    # N4 CH3 (docs/design/CHARTING.md): the price-action chart layer - causal swings, legs, real breaks, swing levels and
    # the Dow trend per degree from the shared lake bars as of a time, with toggles, a debug mode and bar replay that
    # recomputes the layer as of each replayed bar. OFF: GET /api/charts/layers/price-action answers 503 and the chart
    # shows no layer. Reference only - places no orders.
    # N3 S6a: screen history - who passed a daily screen on a past date (point in time: bars closed by then, index
    # membership as of then, delisted names included) and screen fitness (forward returns of its matches against the
    # universe, deflated through the research trial ledger). Shared end-of-day lake bars only. OFF: the routes answer 503.
    # N3 S6b: the rolling screen backtest - rebalance weekly / 4-weekly / monthly, top N by a rank expression, equal or rank
    # weights, next-open fills with the part C slippage and India's delivery charges, against the equal-weight universe and
    # NIFTY 50; deflated through the research trial ledger. Needs screener_history. OFF: 503. A simulation only.
    # N3 S7a: ranking systems - weighted factor trees (weights, higher / lower is better, sector-neutral percentiles) that
    # rank a universe 0-100 with every component shown; a column, a sort key (the S6b backtest's rank_system) and a filter
    # (ScreenQL RankScore("name") > 80). Platform systems with documented formulas. OFF: the routes answer 503 and a screen
    # using RankScore is refused with the reason. Information only - places nothing.
    # N3 S8a: ownership and events in ScreenQL (category E) - Holding / HoldingChange from the shareholding patterns and
    # DaysToEvent from the results / board-meeting / AGM / buyback / dividend calendar and the lake's ex-dates, each as
    # known by the bar's close (point in time). OFF: a screen using them is refused with the reason. Information only.
    # N3 S8c: the per-venue field-availability matrix - a screen run on a venue whose data lacks a field (oi) or a data
    # family (reference lists, ownership, option chains) is refused with where it is available; GET /api/screener/venues
    # gives the matrix. OFF: runs behave as before and the route answers 503.
    # N3 S9: the screener in the Copilot - the agent's build_screen / run_screen (as_of) / explain_results tools and the
    # propose_alert proposal (an alert rule created only when the person who asked approves it), and the plain-language
    # box (POST /api/screener/copilot/nl: a ScreenQL draft the trader checks and edits; needs ai_copilot). OFF: the tools
    # are not offered and the route answers 503. Information only - nothing places an order.
    "screener_copilot": "Screener in the Copilot: build, run, explain screens and propose alerts from the agent, plus the plain-language screen box",
    "screener_venues": "Screener venue matrix: refuse fields and functions a venue's data does not carry, and list what each venue supports",
    "screener_ownership": "Ownership and event screens: promoter / pledge / FII / DII stakes and their changes, days to results, board meetings and ex-dates (point in time; information only)",
    # Wave templates W1 (docs/design/WAVE_TEMPLATES_REVIEW.md WB13, owner question WAVE-16): the causal wave count in
    # ScreenQL - WaveState / WaveType / WaveAlt / WaveClarity from confirmed swings (degrees 1-3), recomputed only on a
    # newly confirmed swing. OFF: the registry hides them and a screen, study or alert rule using one is refused with the
    # reason; wave alerts fire on bar close only. Information only - places no orders.
    "screener_waves": "Wave count in screens: the running wave, its type, the alternate count and the clarity, the wave levels, ratios and "
                      "anchored wave lines and their retest, from confirmed swings (information only)",
    # M99 P5: the Fibonacci + Elliott pack (app/price_action/fib_ew.py) - the ScreenQL functions FibEw(...) / FibEwLevel(...):
    # the zigzag wave C and wave 3 readings, the Fibonacci cluster touch, five waves complete (impulse / diagonal rules),
    # the count's void, the triangle's thrust projection; the "Fibonacci + Elliott" library screens, the chart layer (the
    # Fibonacci tool, clusters, the count with its rule checklist and invalidation lines, marks with "Why?") and the L
    # templates. Every count is an interpretation. OFF: hidden and refused, alert rules pause. Signals only - places no orders.
    "fib_ew_pack": "Fibonacci + Elliott pack: Fibonacci levels and clusters, the wave count's rule checklist and invalidation lines, zigzag wave C and wave 3 readings in screens, on the chart and in templates (a count is an interpretation; signals only, places no orders)",
    # Strategy templates steps 2-3 (docs/design/STRATEGY_TEMPLATES_IMPL.md): the built-in signal recipes (D1, D2, B1, B3, C1, C3, A2, A5) as
    # PAPER strategies - the template list, "Adopt as a paper strategy" (a pre-fill of the trading bot form; the user reviews
    # and saves, nothing starts by itself) and template ids in the deployment / backtest routes and the worker. OFF: the
    # routes answer 404 and a template id resolves to nothing. Signals only; LIVE-1: a template runs PAPER or LIVE (the user's
    # choice, LIVE only while live_trading is on) like any strategy.
    "strategy_templates": "Strategy templates: ready signal recipes (Supertrend flip, moving-average cross, range and channel breakouts and their retests, range edges, structure flip retest) adopted as paper strategies with the user's own settings",
    "screener_rankings": "Ranking systems: weighted multi-factor trees ranking a universe 0-100 with explainable components (information only)",
    "screener_backtest": "Rolling screen backtest: top N matches by a rank, rebalanced, with costs and slippage, against benchmarks, deflated (a simulation; places nothing)",
    "screener_history": "Screen history: who passed on a past date (point in time) and screen fitness - forward returns of matches vs the universe, deflated (information only)",
    # N1 F1: the user's own PAPER book as one risk view - exposure, open risk at the stops by sector bucket (all indices
    # in one), beta to NIFTY 50 from the lake's Daily closes, and the one-sided direction warning. OFF:
    # GET /api/portfolio/risk answers 503. Read-only: it refuses nothing and places no orders.
    "portfolio_risk": "Portfolio risk view of the user's own PAPER book: exposure, open risk by sector bucket, beta to NIFTY 50, one-sided warning (read-only)",
    # N1 F2: the user's own portfolio caps (max exposure in one sector bucket, max open risk at the stops in one
    # bucket, max open positions; each 0 = no limit, set in the PAPER risk settings) refuse new PAPER entries before a
    # proposal and at Approve. Acts only while portfolio_risk is on too. Exits are never refused (ADR-0004).
    "portfolio_risk_caps": "Portfolio caps on new PAPER entries: sector exposure, open risk per bucket, open positions (entries only; exits never refused)",
    # Analyze a chart (docs/design/CHART_ANALYZE.md, PR-A): a user uploads a chart image or pastes a chart link and gets
    # an educational reading of it (the situation and the possibilities, never advice), from the analysis engine in the
    # private package. Beta tenants only (the allow-list). OFF: every /api/chart-analyze route answers 503 and the page
    # and the Charts-page button are hidden. Places no orders.
    "chart_analyze": "Analyze a chart: upload a chart image or paste a chart link for an educational reading (beta; places no orders)",
    # Analyze a chart PR-A3 (the result screen's "Option strikes · from your settings"): what the organisation's OWN option
    # deployment settings on the chart's symbol work out to at the setup's trigger level; the analysis never picks a strike.
    # Acts only while chart_analyze is on too; owner's tenant first. OFF: GET /api/chart-analyze/items/{id}/strikes answers
    # 503 and the block is hidden. Reads only - places no orders.
    "chart_analyze_strikes": "Analyze a chart: option strikes worked out from your own deployment settings at the setup's trigger level (reads only, places no orders)",
    # Analyze a chart PR-A4 (PR-D's share link, CA-5): a private link to the owner's own analysis that only logged-in
    # members of the same organisation can open, expiring (admin setting share_expiry_days) and revocable. The shared
    # copy carries NO security name, NO price, NO date and NOT the chart picture (CLAUDE.md, SEBI): the structure only.
    # Acts only while chart_analyze is on too. OFF: the share routes answer 503 and the Share button is hidden.
    "chart_analyze_share": "Analyze a chart: share a structure-only copy of your analysis with your organisation (no names, no prices; places no orders)",
    # M59 CR-4 (owner order ATP_ORDER_M59): "Advanced analysis (code + AI)" - the user picks the symbol and timeframe of
    # his uploaded chart; AiAlgoDesk's own structure reading of the stored candles (areas of interest, protected levels, the
    # last break, its candle) is drawn by code on a server-rendered chart beside his picture, and the private engine's
    # AI part, when it has one, reads only those facts. No price is read from the picture. Acts only while
    # chart_analyze (and the price-action layer) are on too; OFF until the owner's ✅. Places no orders.
    "chart_analyze_hybrid": "Analyze a chart: advanced analysis - AiAlgoDesk's own structure reading of the stored candles for the symbol and timeframe you pick, drawn beside your chart (places no orders)",
    # M86 W1 (owner order ATP_ORDER_M86; docs/design/M86_PLAN.md): the book-knowledge chart reader in the Copilot - AiAlgoDesk's
    # own rendered charts of the stored candles (or his own uploaded chart) read by the private package's reader
    # in Abhi's method or one independent book strategy; the model and effort are platform
    # settings, the API key a server secret, his own daily cost cap OFF by default. Read-only (ADR-0006). OFF:
    # /api/chart-reader/* answers 503.
    "chart_reader": "Chart reader: the private reader's reading of a chart in the method or one book strategy (read-only, places no orders)",
    # N4 CH6 (docs/design/CHARTING.md): ScreenQL expressions drawn as chart studies, computed by the screener's own runtime
    # from the shared lake bars as of a time (lines for numbers, marks for conditions). OFF: GET /api/charts/studies
    # answers 503 and the chart shows no study panel. Reference only - places no orders.
    "chart_studies": "Chart studies: ScreenQL expressions drawn on the chart by the screener's own engine, as of any bar (reference only, places no orders)",
    "chart_price_action": "Price-action chart layer: swings, legs, breaks, swing levels and trend per degree, as of any bar, with replay (reference only, places no orders)",
    # H-C4 (Copilot spec C4): "analyze <symbol>" - technical, options, news and macro views from the read tools and the
    # rules' summary (readings that lean up / down, risks, possibilities). Rules-only wording: no model is called and no
    # AI text is shown (docs/OPEN_QUESTIONS.md HC4-5); no order, no proposal (ADR-0006). OFF: POST /api/ai/analyze is 503.
    "ai_multiview": "Copilot multi-view analysis: technical, options, news and macro views of a symbol with a rules-generated summary (no advice, no orders)",
    # N4 CH4a: the trades layer - the caller's own PAPER trades (entries, exits, open stop / target) on the chart of
    # their instrument, as of a time (replay never shows a trade or an exit before it happened). OFF: GET
    # /api/charts/layers/trades answers 503 and the chart shows no trades. Read-only - places no orders.
    "strategy_chart": "Strategy-first chart (SFC): pick your own strategy on the chart - only its indicators, its signals and trades on every closed bar, from the same evaluator as the backtest and the bot (reference only, places no orders)",
    "chart_trades_layer": "Trades chart layer: your own PAPER trades on the chart, as of any bar (read-only, places no orders)",
    # N4 CH4b: option / future contract charts and synthetic spreads - daily bars and OI from the shared lake's F&O
    # bhavcopy rows, contract search from the instrument master, chain -> chart links, a COMPUTED daily IV (labelled).
    # OFF: /api/charts/contracts/* answer 503 and the option chain shows no chart links. Reference only - places no orders.
    "chart_contracts": "Contract charts: daily option / future and spread charts with OI from the shared history (reference only, places no orders)",
    # N4 CH4c: on top of chart_contracts - an underlying's futures basis, annualised carry, calendar spread and rollover %
    # per trade date from the shared daily history (shared-licensed sources only). OFF: the route answers 503 and the
    # contract chart shows no link to it. Reference only, places no orders.
    "chart_futures_basis": "Futures basis charts: basis, cost of carry, calendar spread and rollover from the shared history (reference only, places no orders)",
    # U9 TX2 (docs/specs/ATP_SCREENER_TAXONOMY_ADDENDUM.md §4): the screen library's confluence view (symbols ranked by
    # how many methods flag them), generated short mirrors of the long pre-built screens and watch-then-trigger lists,
    # on top of `screener_v2` and `screener_gallery`. OFF: /api/screener/library/* answer 503 and the Screener page shows
    # none of it. Research only - closed bars, no recommendation, places no orders.
    "screener_tx2": "Screen library tools: confluence view, short mirror screens and watch-then-trigger lists on the Screener page (research only)",
    # UI2-0 (UI v2 proposal §12, owner-approved): the redesigned navigation and pages, switched on page by page as each
    # UI2-n PR lands. OFF: every page renders exactly what it renders today. Layout only - places no orders and changes
    # no trading behaviour; the frontend reads it once through the shared useFeatures() hook.
    "ui_v2": "UI v2: the redesigned navigation and pages (layout only; places no orders)",
    # AMW-2 (docs/design/AMW_PORT.md §4.1): personal named watchlists - saved symbol lists the Screener ("My watchlists")
    # and the Scanner ("Load watchlist") load as their universe. OFF: /api/watchlists/* answers 404 and neither page
    # shows them. A list of names only: nothing scans, alerts or places an order.
    "watchlists": "Watchlists: your own named symbol lists, loadable as the Screener and Scanner universe",
    # M91 (owner order): each watchlist's "Screen" dropdown (his own saved screens): matches on top, the rest dimmed, re-checked
    # on bar close for the list on screen; the same screen drawn on a stock's chart from the one shared evaluation; an alert
    # on new matches only when he turns it on. Needs `watchlists` and `screener_v2`. OFF: no dropdown, the routes answer 503.
    "watchlist_screen": "Watchlist screen: your own saved screen on a watchlist (matches on top) and drawn on the stock's chart (informational, places no orders)",
    # N2-3 (P1 spec 1.5, docs/design/N2_P1FGH.md): decision tools - the risk-of-ruin / Kelly calculator on typed inputs
    # (prefilled from the user's own figures) and the what-if for the user's own open positions (P&L now, on a later
    # day with an IV shift, and at expiry, at the spot and IVs typed in). OFF: /api/decision/* answers 404. Information
    # only: nothing sizes, places or closes an order.
    # N2-4: also the exposure view (own positions by underlying and sector, beta, correlated pairs, from the daily lake)
    # and the expected-move cone on the chart.
    "decision_tools": "Decision tools: risk-of-ruin and Kelly calculator, what-if for your own open positions, exposure and correlation view, expected-move cone on the chart (information only)",
    # N7 C2b: the backtest execution models after C2 PR 1 - next_open fill, spread_half / volume_share slippage, fixed_ms
    # latency (docs/design/C2_MODELS.md). OFF: a backtest naming one is refused with the reason; the defaults are unchanged.
    "backtest_models": "Backtest execution models: next-open fills, spread / volume-share slippage and order latency (opt-in per run)",
    # Owner order 23 Oct (app/backtest/bar_source.py): backtests without a daily broker login. With no usable broker
    # session, a Daily / Weekly backtest runs on the shared lake's stored end-of-day history (NSE daily files, the R2 daily
    # import - never the owner's private 1-minute store); intraday still needs a broker. OFF: every backtest path answers
    # exactly as before (no broker session = 409). A simulation only: places no orders.
    "backtest_stored_history": "Backtests on AiAlgoDesk's stored daily history when no broker is connected (Daily and Weekly; intraday needs a broker)",
    # S10 (SCREENER_SPEC §5 S10, Phase 0 slice): the ETF screen (J) - NSE ETFs from the shared end-of-day history with
    # traded value and the tracking difference against the index each tracks. OFF: GET /api/screener/etf answers 503 and
    # the Screener page shows no ETF button. Information only, no recommendation, places no orders.
    "screener_etf": "ETF screen: NSE ETFs with traded value and tracking difference against their index, from the shared end-of-day history (information only)",
    # S10 seam: the WhatsApp alert channel (a Business gateway, approved template + opt-in, paid plans) and the SMS
    # channel's India DLT fields (entity id, template id, sender header). OFF: such a channel or field is refused (403).
    "alerts_whatsapp_dlt": "WhatsApp alert channel and SMS DLT fields (India) for out-of-app alerts",
    # AUD-T4 (owner audit 28 Oct; app/paper/report_card.py; needs `ui_v2`): the paper report card on the Trading bot page -
    # the user's own closed PAPER trades per bot and per strategy (closed trades, win %, average R, credit kept, max
    # drawdown, plan followed from journal tags) and a share image made on his device. A forward test, not a backtest;
    # read-only. OFF: GET /api/paper/report-card answers 404 and the card is hidden.
    "paper_report_card": "Paper report card: your own closed paper trades per bot and per strategy, with a share image made on your device",
    # AUD-T6 (owner audit 28 Oct; BR-M3 / BR-R1; app/setup_recall; needs `ui_v2`): on a journal row and an entry approval,
    # the user's own past closed trades whose context stored at entry matches exactly (setup, side, holding, bot
    # timeframe), closed before that entry; and on a closed journal row what the stored entry context said next to what
    # happened. Read-only, no new chart reading. OFF: GET /api/setup-recall/* answers 404 and nothing is shown.
    "setup_recall": "Similar setups: your own past trades with the same stored setup, and what the context said vs what happened",
    # AUD-T5 (owner audit 28 Oct; app/charts/read_chart.py; needs `ui_v2` and `market_zones`): "Read this chart" on the
    # Charts page - the existing structure reader (the price-action layer, the stored areas with their lifecycle, the
    # ported Daily trend fold and the ported level gate's commitment candle), unchanged, as of the last closed bar.
    # Read-only, the user's own chart only. OFF: GET /api/charts/read answers 404 and the button is hidden.
    "read_chart": "Read this chart: the areas, their state, the pullback state and the commitment candle as of the last closed bar",
    # M75 W-2 (owner order M75 CW-1; docs/design/M75_REVIEW.md; needs `ui_v2`): the chart workspace in the Copilot's
    # "Read the chart" tab - any symbol or futures / option contract and timeframe, the chart full width on a phone,
    # and the chart's reading (the existing read service, `read_chart`) starting by itself when a chart opens. Read-only;
    # nothing places an order. OFF: the tab shows Market Pulse as before.
    "copilot_workspace": "Copilot chart workspace: a chart with its reading inside the Copilot's Read the chart tab",
    # M77 SX-2 (owner order M77; app/study; needs `ui_v2`): "Save study" - the server's own snapshot of a chart study
    # (bars, areas, structure, his drawings and notes), listed and searched in My studies, downloaded as JSON (PDF / PNG
    # / CSV follow in SX-3..SX-5) and part of "Download my data". Read-only. OFF: /api/studies/* answers 404.
    # M75 W-8 (owner order M75 CW-6; needs `ui_v2`): trigger plans - "set and wait": his condition (a price level by touch
    # or by a closed candle of his timeframe, inside his own time window) -> his order(s) -> his exits; fired once by the
    # worker through the order ticket's own place (PAPER = LIVE, every check again). OFF: /api/trigger-plans/* answers
    # 404 and the worker fires no plan.
    "trigger_plans": "Trigger plans: his own set-and-wait plans (condition, orders, exits), fired once through the order ticket",
    # M75 W-10 (DECISIONS 1 Nov M75Q-1 / TM-23; needs `trigger_plans`): a simple price plan may wait at his broker as a GTT
    # when he chose so in his Trade settings - LIVE accounts only, never a plan that asks him first; any kill switch
    # cancels the GTTs first; the Phase 0 lock refuses the create. OFF: every plan waits in AiAlgoDesk's trigger engine.
    "broker_gtt": "Broker GTT: a simple price plan waits at his own broker (LIVE only, his own opt-in); kill switches cancel it first",
    # M88-R (owner order M88; app/daily_report; needs `ui_v2`): the shared daily AI market report - EOD data only, one AI
    # request a trading day on the admin's own key, stored and read by every user (no per-user AI call); descriptive only.
    # OFF: /api/daily-report/* answers 404, the Copilot card is hidden and nothing is built.
    "shared_daily_report": "Daily market report: one shared, stored end-of-day AI report a trading day (information only, not advice)",
    "study_export": "Save study: your own saved chart studies (Save study, My studies, PDF / image / CSV / JSON downloads) - information only",
    # AMW-1 (docs/design/AMW_PORT.md §4.1): the plan limits of the AMW port's features (watchlists, symbols per screener
    # run, reports a day, report retention and storage, report schedules and their shortest interval, Strategy Lab
    # strategies and CPU seconds). OFF: none of them is enforced and Billing shows none of them; the B2 limits are unchanged.
    "plan_limits_v2": "Plan limits v2: watchlists, symbols per screener run, reports, report schedules and Strategy Lab limits per plan",
    # Runner S3 (docs/design/USER_RUNNER.md; app/runner_link; needs `ui_v2`): the AiAlgoDesk side of the user's own runner - device
    # pairing (one-time code + the device's Ed25519 key), the signed heartbeat, the read-only mirror of his runner's orders /
    # positions / audit rows and the "runner offline" alert. AiAlgoDesk never sets a runner's kill switch, never evaluates a runner
    # user's strategy and never places an order for him. OFF: /api/runner/* answers 404 (X-Feature-Disabled), no alert.
    "user_runner": "My runner: pair your own runner, its heartbeat, read-only copies of its orders and positions, and the offline alert (places no orders)",
    # AUD-T3 (owner audit 28 Oct; app/deployments/why.py; needs `ui_v2`): the "Why no trade" timeline on a bot's card -
    # the last closed bars with the reason it did or did not trade. Information only: the worker writes the log either way
    # and never reads it. OFF: GET /api/deployments/{id}/why answers 404 and the card is hidden.
    "why_no_trade": "Why no trade: the last closed bars of a bot with the reason it did or did not trade",
    # New flags: add ONE entry, in its alphabetical position (not at the end), so parallel branches do not conflict on
    # the same line. A registered flag is OFF by default automatically (DEFAULT_OFF_FLAGS below is computed).
}
# Flags that start ON (kill-flag semantics: a feature is on until the operator turns it off). This list is CLOSED: it
# holds exactly the flags that were ON by default before DEFAULT_OFF_FLAGS was computed, plus the ones the owner himself
# ordered ON by default (DECISIONS). Do not add to it otherwise - never turn a flag on; tests/test_flags_default_off_computed.py
# pins both sets.
DEFAULT_ON_FLAGS: frozenset[str] = frozenset({
    "ai_copilot",          # Phase N kill switch for AI strategy drafts; the AI never places orders (ADR-0006)
    "ai_one_key",          # owner decision AI-KEY-Q1: every user's own AI key, ON for everyone (new organisations too);
                           # needs ui_v2; the AI never places, blocks or changes an order (ADR-0006)
    "backtest_optimizer",  # Phase N kill switch for optimisation grid runs; a simulation, places no orders
    "colour_v2",           # owner ✅ 24 Oct (DECISIONS): colour v2 ON by default; layout only, needs ui_v2, places no orders
    "amw_a1_bot",          # owner 2 Dec (AMW-BOT, INBOX "default active on paper mode, default on"): the owner's organisation
                           # only, PAPER; user organisations need amw_a1_bot_users (OFF); never LIVE by itself
    "colour_v3",           # owner 28 Oct (DECISIONS, UX-14): colour v3 ON by default, the flag kept to turn it off; layout only
    "marketplace",         # Phase N kill switch for marketplace listings and subscriptions
    "options_builder",     # P1-c1 research-only payoff tool, places no orders; saving is options_builder_saved (OFF)
    "phase0_paper_only",   # owner order M55 S1: the PAPER-only lock ON by default in every deployment mode; only the
                           # owner may turn it off (app/platform/live_owner.py). `live_trading` is OFF by default (M55 S1).
    "public_api",          # Phase N kill switch for public API keys and /api/public/v1
    "self_signup",         # Phase N kill switch for public registration (OFF = invite-only); beta_cohort_gate is separate
    "terminal",            # owner ✅ 25 Oct (DECISIONS, T-D1): the Terminal ON for all users; needs ui_v2; orders go
                           # through the existing ticket (PAPER in Phase 0)
})
# Phase BB/BE: every other registered flag starts OFF until the operator turns it on. Computed, so a new flag is OFF by
# default as soon as it is registered in FEATURE_FLAGS - there is no second list to edit.
DEFAULT_OFF_FLAGS: frozenset[str] = frozenset(FEATURE_FLAGS) - DEFAULT_ON_FLAGS


# LIVE-1: the former PAPER-only lock, now derived from `live_trading` (see feature_flags).
PAPER_ONLY_FLAG = "phase0_paper_only"
PAPER_ONLY_FOLDED = ("'phase0_paper_only' follows live_trading now (one live switch): it cannot be set on its own. "
                     "Turn live_trading on or off instead. Nothing was changed.")


async def feature_flags(session: AsyncSession) -> Dict[str, Dict]:
    stored = (await _get(session, KEY_FEATURE_FLAGS)).get("flags") or {}
    if not isinstance(stored, dict):
        stored = {}
    result: Dict[str, Dict] = {}
    for name, description in FEATURE_FLAGS.items():
        entry = stored.get(name) or {}
        # Phase 0 deployment mode only: a seeded flag with no stored entry resolves to its (restrictive) seed value.
        phase_default = deployment_phase.default_for(name)
        default = (name not in DEFAULT_OFF_FLAGS) if phase_default is None else phase_default
        result[name] = {"on": bool(entry.get("on", default)), "tenants": sorted(int(t) for t in entry.get("tenants") or []),
                        "description": description}
    # LIVE-1 (owner order: ONE live switch): the PAPER-only lock is no longer a second switch - it is derived from
    # `live_trading` (ON = the lock off for everyone; OFF = the lock on for everyone). A stored `phase0_paper_only` entry
    # is ignored, so every layer that reads the lock (entry_blocks, the broker chokepoint, the worker, assert_paper and
    # the trader's view) follows the one switch (app/platform/live_switch.py).
    from app.platform import live_switch
    if PAPER_ONLY_FLAG in result:
        result[PAPER_ONLY_FLAG] = {**result[PAPER_ONLY_FLAG], "on": not live_switch.live_on(result), "tenants": []}
    return result


async def flag_listing(session: AsyncSession, user: User | None = None) -> Dict[str, Dict]:
    """UX1: the admin Feature flags list - `feature_flags` plus each flag's catalog entry (app/platform/flag_catalog.py)
    and its default (`default_on`: the value with nothing stored, the Phase 0 seed included). M80 F3: with the admin
    `user`, each flag that names live checks also carries `checks` ([{id, label, ok}], app/platform/flag_state.py)."""
    from app.platform import flag_state
    from app.platform.flag_catalog import info_for
    from app.platform.trader_pack import PACK as pack

    flags = await feature_flags(session)
    missing = engine_missing_flags()
    for name, entry in flags.items():
        phase_default = deployment_phase.default_for(name)
        entry.update(info_for(name), default_on=(name not in DEFAULT_OFF_FLAGS) if phase_default is None else phase_default)
        if entry.get("fate") == "finish" and name in pack:
            # P2-1 FA-1: an unfinished flag the trader pack turns on is visible to users while it finishes - say so.
            entry["fate_note"] = f"In the trader pack; {entry['fate_note'][0].lower()}{entry['fate_note'][1:]}"
        if name in missing:
            entry["unavailable_reason"] = missing[name]          # the admin sees the real reason; users never do
    if user is not None:
        wanted = sorted({p for name in flags for p in flag_state.status_for(name).probes})
        results = await flag_state.run_probes(session, user, wanted)
        for name, entry in flags.items():
            checks = flag_state.checks_for(name, results)
            if checks:
                entry["checks"] = checks
    return flags


# User-friendly pass item 7: a feature whose server-side engine is absent is unavailable to users, whatever its flag.
# Analyze a chart needs the private analysis engine (app/chart_analyze/provider.py); without it the user nav hides the
# page, a direct visit shows "Coming soon", and only the admin flag list says why.
ENGINE_FLAGS = ("chart_analyze", "chart_analyze_strikes", "chart_analyze_share", "chart_analyze_hybrid")
ENGINE_MISSING_REASON = "The chart analysis engine (private package) is not installed on this server, so users do not see this feature."


# M66 EN-1: the signal engine of the private package (app/engine_provider/loader.py); without it `trade_engine` is
# unavailable whatever its stored state (admin / owner only; OFF by default).
TRADE_ENGINE_FLAGS = ("trade_engine", "preopen_charts")
SRV2_BOT_FLAGS = ("srv2_bot",)
SRV2_BOT_MISSING_REASON = "The 15M SRv2 bot (private package) is not installed on this server, so this feature is unavailable."
# AMW-BOT B1 / B2: the AMW A1 engine of the private package (app/amw_a1/loader.py); without it the bot is unavailable.
AMW_BOT_FLAGS = ("amw_a1_bot", "amw_a1_bot_users")
AMW_BOT_MISSING_REASON = "The AMW A1 engine (private package) is not installed on this server, so this feature is unavailable."
TRADE_ENGINE_MISSING_REASON = "The signal engine (private package) is not installed on this server, so this feature is unavailable."
# M86 W1: the chart reader of the private package (app/chart_reader/loader.py); without it `chart_reader` is unavailable.
CHART_READER_FLAGS = ("chart_reader",)
CHART_READER_MISSING_REASON = "The chart reader (private package) is not installed on this server, so this feature is unavailable."


def engine_missing_flags() -> Dict[str, str]:
    """{flag: reason} for each flag whose engine is not installed here (empty when every engine is).

    Runner S6: the runner image leaves the loader packages out (docs/design/USER_RUNNER.md, S1 results); an absent
    loader package reads as "engine unavailable", never as a crash."""
    missing: Dict[str, str] = {}
    try:
        from app.chart_analyze import provider as chart_engine
        chart_loaded = chart_engine.load() is not None
    except ImportError:
        chart_loaded = False
    if not chart_loaded:
        missing.update({name: ENGINE_MISSING_REASON for name in ENGINE_FLAGS})
    try:
        from app.engine_provider import loader as trade_engine
        trade_loaded = trade_engine.load() is not None
    except ImportError:
        trade_loaded = False
    if not trade_loaded:
        missing.update({name: TRADE_ENGINE_MISSING_REASON for name in TRADE_ENGINE_FLAGS})
    try:
        from app.chart_reader import loader as chart_reader
        reader_loaded = chart_reader.load() is not None
    except ImportError:
        reader_loaded = False
    if not reader_loaded:
        missing.update({name: CHART_READER_MISSING_REASON for name in CHART_READER_FLAGS})
    try:
        from app.srv2bot import loader as srv2_bot
        bot_loaded = srv2_bot.load() is not None
    except ImportError:
        bot_loaded = False
    if not bot_loaded:
        missing.update({name: SRV2_BOT_MISSING_REASON for name in SRV2_BOT_FLAGS})
    try:
        from app.amw_a1 import loader as amw_a1
        amw_loaded = amw_a1.load() is not None
    except ImportError:
        amw_loaded = False
    if not amw_loaded:
        missing.update({name: AMW_BOT_MISSING_REASON for name in AMW_BOT_FLAGS})
    return missing


def _entry_enabled(entry: Optional[Dict], tenant_id: Optional[int]) -> bool:
    """One flag's answer from its resolved entry: unknown flags are ON; otherwise ON, or the tenant is allow-listed."""
    if entry is None:
        return True
    if entry["on"]:
        return True
    return tenant_id is not None and tenant_id in entry["tenants"]


async def flag_enabled(session: AsyncSession, name: str, tenant_id: Optional[int] = None) -> bool:
    flags = await feature_flags(session)
    return _entry_enabled(flags.get(name), tenant_id)


def legal_open_placeholders() -> Dict[str, List[str]]:
    """Z10-f: {slug: [placeholder, ...]} for every legal document that still has an unfilled [PLACEHOLDER]."""
    from app.legal import documents
    return {slug: doc.open_placeholders() for slug, doc in documents.documents().items() if doc.open_placeholders()}


class FlagNotBuilt(ValueError):
    """M80 F4: turning on a flag whose feature is not built yet (the route answers 409 with this reason)."""


async def set_flag(session: AsyncSession, user: User, name: str, *, on: bool, tenants: Optional[List[int]] = None,
                   override_open_placeholders: bool = False, session_id: int | None = None,
                   confirm: str | None = None) -> Dict[str, Dict]:
    if name not in FEATURE_FLAGS:
        raise ValueError(f"Unknown feature flag '{name}' - known: {sorted(FEATURE_FLAGS)}")
    from app.platform.flag_catalog import REMOVED_FROM_VIEW
    if name in REMOVED_FROM_VIEW and (on or tenants):
        # P2-1 FA-2 (owner ✅ 26 Oct): removed from view - it stays off; turning it off is always allowed.
        raise ValueError(f"'{name}' was removed from view (P2-1): {REMOVED_FROM_VIEW[name]}")
    from app.platform import flag_state
    if flag_state.is_not_built(name) and (on or tenants):
        # M80 F4: a flag that is not built yet cannot be turned on (nor allow-listed); turning it off always works.
        raise FlagNotBuilt(flag_state.not_built_reason(name))
    if name == PAPER_ONLY_FLAG:
        # LIVE-1: the lock is derived from live_trading (one switch); it is not set on its own.
        raise ValueError(PAPER_ONLY_FOLDED)
    # M55 S1: `live_trading` on - the owner only, two-factor checked, typed confirmation
    # (app/platform/live_owner.py; audited either way, a refusal raises LiveOwnerRefused or the step-up refusal).
    from app.platform import live_owner
    await live_owner.ensure_may_open_live(session, user, name, on=on, tenants=tenants, session_id=session_id, confirm=confirm)
    if name == "live_trading":
        # LIVE-1: live_trading is the one switch - the former "no live_trading while phase0_paper_only is on" refusal of
        # the Phase 0 deployment mode is folded into it (the lock now follows this flag).
        # M55 S1b: the allow-list of `live_trading` is the owner's per-organisation LIVE grant (live_owner.set_org_grant);
        # the switch only changes `on` and keeps the granted list.
        if tenants:
            raise ValueError(live_owner.GRANT_VIA_LIST)
        tenants = await live_owner.granted_orgs(session)
    open_items = legal_open_placeholders() if name == "legal_pages" and (on or tenants) else {}
    if open_items and not override_open_placeholders:
        listed = "; ".join(f"{slug}: {', '.join(items)}" for slug, items in sorted(open_items.items()))
        raise ValueError(f"The legal pages still have open placeholders ({listed}). Fill them in (and have the text reviewed) "
                         "first, or switch the flag on with override_open_placeholders = true")
    if open_items:
        await write_audit_log(session, None, user.id, "legal_pages_placeholder_override",
                              ", ".join(f"{slug}:{len(items)}" for slug, items in sorted(open_items.items())))
    current = await _get(session, KEY_FEATURE_FLAGS)
    flags = current.get("flags") or {}
    flags[name] = {"on": on, "tenants": sorted({int(t) for t in (tenants or [])})}
    await _set(session, KEY_FEATURE_FLAGS, {"flags": flags}, user)
    await write_audit_log(session, None, user.id, "feature_flag_set", f"{name}: on={on} tenants={flags[name]['tenants'] or '-'}")
    await session.commit()
    return await feature_flags(session)


async def features_for_tenant(session: AsyncSession, tenant_id: Optional[int]) -> Dict[str, bool]:
    # UI2-0 review M3: the stored flags are read and resolved once, then every flag is answered from that one result
    # (same answer as flag_enabled per flag, which re-read and re-resolved all flags for each of them: N x N work on
    # every GET /api/system/features, which the UI v2 shell re-reads as the trader moves between pages).
    flags = await feature_flags(session)
    answer = {name: _entry_enabled(flags.get(name), tenant_id) for name in FEATURE_FLAGS}
    from app.platform import live_switch
    # LIVE-1 / B1 (owner 14 Nov): the one switch, and LIVE through AiAlgoDesk's server only for the owner's organisation - every
    # other organisation is answered `live_trading` off / `phase0_paper_only` on, so its Live choice shows as unavailable.
    org_open = live_switch.live_on(flags) and await live_switch.live_allowed(session, tenant_id)
    answer[live_switch.FLAG] = org_open
    if PAPER_ONLY_FLAG in answer:
        answer[PAPER_ONLY_FLAG] = not org_open
    for name in engine_missing_flags():                     # item 7: no engine, no feature for users
        if name in answer:
            answer[name] = False
    if answer.get("ai_platform_key") and tenant_id is not None:
        # Owner decision AI-KEY: the platform AI key is the owner's organisation's only (app/ai/platform_key.platform_on,
        # same rule as platform_key.is_owner_org; read here through phase0_lock so the runner's closure reaches no app.ai).
        from app.platform import phase0_lock
        owner = await phase0_lock.owner_tenant_id(session)
        answer["ai_platform_key"] = owner is not None and int(tenant_id) == owner
    return answer


async def require_flag(session: AsyncSession, name: str, tenant_id: Optional[int]) -> None:
    """Raises 503 with a machine-readable header when the operator has turned a feature off."""
    if not await flag_enabled(session, name, tenant_id):
        from fastapi import HTTPException
        raise HTTPException(status_code=503, detail=f"The '{name}' feature is currently disabled by the platform operator",
                            headers={"X-Feature-Disabled": name})


# --- Phase V1: risk ceilings ----------------------------------------------------------------------
# A ceiling is the most a member may set for one of his risk limits (and, for the stop cool-down, the least). M68 PR-5
# (TS1-048, owner decision D2, provisional default M68Q-2): there is NO ceiling unless a platform admin sets one - for
# every organisation, or for one team (organisation). The old built-in ceilings (2 % / 5 % / 10 % / 25 %) are gone.
# `warn_at_pct` (TS1-059): an admin's limit of the risk hierarchy warns when its use reaches this % of the limit (a
# notice only, never a block); not set = no warning notice. Enforced at the settings API and, belt and braces, clamped
# at runtime on every entry - only where a ceiling is set.
KEY_RISK_CEILINGS = "risk_ceilings"
CEILING_MAX_KEYS = ("risk_per_trade_pct", "max_daily_loss_pct", "max_portfolio_risk_pct", "dd_level_2_pct")
CEILING_KEYS = (*CEILING_MAX_KEYS, "min_stop_cooldown_minutes", "warn_at_pct")
# A row saved before M68 held EVERY key (a save wrote the merged dict, built-ins included), so it cannot tell an admin's
# value from a built-in one: a stored value equal to the old built-in reads as not set (the TT12-1 rule). A save from
# now on stores only what the admin set, marked `m68`, and is read exactly.
LEGACY_RISK_CEILINGS: dict[str, float] = {"risk_per_trade_pct": 2.0, "max_daily_loss_pct": 5.0, "max_portfolio_risk_pct": 10.0,
                                          "dd_level_2_pct": 25.0, "min_stop_cooldown_minutes": 0.0}


def _ceiling_key(tenant_id: int | None) -> str:
    return KEY_RISK_CEILINGS if tenant_id is None else f"{KEY_RISK_CEILINGS}:tenant:{int(tenant_id)}"


def _ceiling_values(stored: dict) -> dict[str, float]:
    """The ceilings an admin set in one stored row (only the set ones; a value that is not a positive number is dropped)."""
    own = stored.get("m68") is True
    raw = stored.get("values") if own else stored
    out: dict[str, float] = {}
    for key in CEILING_KEYS:
        if not isinstance(raw, dict) or key not in raw:
            continue
        try:
            value = float(raw[key])
        except (TypeError, ValueError):
            continue
        if not math.isfinite(value) or value <= 0 or (key == "warn_at_pct" and value > 100):
            continue
        if not own and LEGACY_RISK_CEILINGS.get(key) == value:
            continue                                   # a built-in written by a pre-M68 save, not the admin's own value
        out[key] = value
    return out


async def admin_risk_ceilings(session: AsyncSession, tenant_id: int | None = None) -> dict[str, float | None]:
    """What a platform admin set at one scope (every organisation, or one team): every key, None = not set."""
    values = _ceiling_values(await _get(session, _ceiling_key(tenant_id)))
    return {key: values.get(key) for key in CEILING_KEYS}


async def risk_ceilings(session: AsyncSession, tenant_id: int | None = None) -> dict[str, float]:
    """The ceilings in force for `tenant_id`'s members: only the set ones (an empty dict = no ceiling at all). With a
    platform-wide and a team value for the same key the stricter applies (the smaller top, the longer cool-down, the
    earlier warning)."""
    out = _ceiling_values(await _get(session, KEY_RISK_CEILINGS))
    if tenant_id is not None:
        for key, value in _ceiling_values(await _get(session, _ceiling_key(tenant_id))).items():
            if key not in out:
                out[key] = value
            else:
                out[key] = max(out[key], value) if key == "min_stop_cooldown_minutes" else min(out[key], value)
    return out


async def set_risk_ceilings(session: AsyncSession, user: User, values: dict[str, float | None],
                            tenant_id: int | None = None) -> dict[str, float | None]:
    """A platform admin sets (a number) or clears (None) ceilings for every organisation or for one team. Keys not sent
    keep their value. Returns that scope's ceilings, every key (None = not set)."""
    current = {k: v for k, v in (await admin_risk_ceilings(session, tenant_id)).items() if v is not None}
    for key, value in values.items():
        if key not in CEILING_KEYS:
            raise ValueError(f"Unknown risk ceiling '{key}' - known: {sorted(CEILING_KEYS)}")
        if value is None:
            current.pop(key, None)
            continue
        number = float(value)
        if not math.isfinite(number) or number <= 0:
            raise ValueError(f"{key} must be a positive number, or empty for no ceiling")
        if key in (*CEILING_MAX_KEYS, "warn_at_pct") and number > 100:
            raise ValueError(f"{key} must be at most 100")
        current[key] = number
    await _set(session, _ceiling_key(tenant_id), {"m68": True, "values": current}, user)
    await write_audit_log(session, tenant_id, user.id, "risk_ceilings_set",
                          (f"team {tenant_id}: " if tenant_id is not None else "all: ")
                          + (", ".join(f"{k}={v:g}" for k, v in sorted(current.items())) or "none"))
    await session.commit()
    return await admin_risk_ceilings(session, tenant_id)


def ceiling_violations(cfg, ceilings: Dict[str, float]) -> List[str]:
    """Why a tenant's RiskConfig may not be saved as given (only against a ceiling that is set)."""
    errors: List[str] = []
    for key in CEILING_MAX_KEYS:
        value = float(getattr(cfg, key, 0.0) or 0.0)
        if key in ceilings and value > ceilings[key]:
            errors.append(f"{key} {value:g} exceeds the ceiling your admin set ({ceilings[key]:g})")
    minimum = ceilings.get("min_stop_cooldown_minutes", 0.0)
    if minimum and float(getattr(cfg, "stop_cooldown_minutes", 0) or 0) < minimum:
        errors.append(f"stop_cooldown_minutes must be at least {minimum:g} (set by your admin)")
    return errors


def clamp_config(cfg, ceilings: Dict[str, float]):
    """(config within the ceilings, notes saying what was clamped). Runtime safety net for settings saved before an admin
    set or lowered a ceiling; with no ceiling set (the default) the config is returned unchanged."""
    updates = {}
    notes: List[str] = []
    for key in CEILING_MAX_KEYS:
        value = float(getattr(cfg, key, 0.0) or 0.0)
        if key in ceilings and value > ceilings[key]:
            updates[key] = ceilings[key]
            notes.append(f"{key} {value:g} capped at the ceiling your admin set ({ceilings[key]:g})")
    minimum = ceilings.get("min_stop_cooldown_minutes", 0.0)
    if minimum and float(getattr(cfg, "stop_cooldown_minutes", 0) or 0) < minimum:
        updates["stop_cooldown_minutes"] = int(minimum)
        notes.append(f"stop_cooldown_minutes raised to the minimum your admin set ({minimum:g})")
    return (cfg.model_copy(update=updates) if updates else cfg), notes


# --- Phase X: marketplace terms ---------------------------------------------------------------------

KEY_MARKETPLACE_TERMS = "marketplace_terms"
MARKETPLACE_TERMS_DEFAULT: Dict[str, float] = {
    "platform_fee_pct": 20.0,        # the platform's share of every paid listing, frozen per listing at publish
    "min_payout": 500.0,             # a creator can request a payout once this much is available (INR)
    "max_listing_price": 50000.0,    # the highest one-time price a creator may ask (INR)
}


async def marketplace_terms(session: AsyncSession) -> Dict[str, float]:
    stored = await _get(session, KEY_MARKETPLACE_TERMS)
    out = dict(MARKETPLACE_TERMS_DEFAULT)
    for key in out:
        if key in stored:
            try:
                out[key] = float(stored[key])
            except (TypeError, ValueError):
                continue
    return out


async def set_marketplace_terms(session: AsyncSession, user: User, values: Dict[str, float]) -> Dict[str, float]:
    current = await marketplace_terms(session)
    for key, value in values.items():
        if key not in MARKETPLACE_TERMS_DEFAULT:
            raise ValueError(f"Unknown marketplace term '{key}' - known: {sorted(MARKETPLACE_TERMS_DEFAULT)}")
        number = float(value)
        if key == "platform_fee_pct" and not 0 <= number <= 90:
            raise ValueError("platform_fee_pct must be between 0 and 90")
        if key != "platform_fee_pct" and number < 0:
            raise ValueError(f"{key} cannot be negative")
        current[key] = number
    await _set(session, KEY_MARKETPLACE_TERMS, current, user)
    await write_audit_log(session, None, user.id, "marketplace_terms_set", ", ".join(f"{k}={v:g}" for k, v in sorted(current.items())))
    await session.commit()
    return current
