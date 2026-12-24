"""M80 (owner order 1 Nov): the truthful status of every feature flag, for the admin Feature flags list only.

The old `FlagInfo.status` (app/platform/flag_catalog.py) is the static audit label of 22 Oct; it stays as it was for
every reader of it (the trader pack's "decision" rule, the P2-1 fates). This module is the re-audit against the code of
main (docs/design/M80_FLAG_AUDIT.md holds the evidence per flag) and splits the one badge into exact states:

- `ready`             - built and tested; a user gets it when it is on;
- `behind_the_scenes` - built and tested; nothing new to see;
- `needs_setup`       - built; works once the named item is set up (`item`), in the named place (`where`);
- `not_built`         - a part is missing (`item` says what, `order` the roadmap item): the admin switch is disabled and
                        the server refuses to turn it on (409); turning it off always works;
- `decision`          - an owner / compliance decision (`item` says which).

`probes` names the live checks (F3) the admin list runs for the flag: cheap reads of this server's own state (a row in
the database, a setting, whether a package imports) - never a network call, never a secret or any part of one. The
probes answer only inside the admin flag list (SUPER_ADMIN + two-factor, app/platform/routes.py).
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Literal, NamedTuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User

FlagState = Literal["ready", "behind_the_scenes", "needs_setup", "not_built", "decision"]

STATE_LABELS: dict[str, str] = {
    "ready": "Ready",
    "behind_the_scenes": "Ready (behind the scenes)",
    "needs_setup": "Needs your setup",
    "not_built": "Not built yet",
    "decision": "Owner decision",
}
# The states a user gets something from today (no reason required).
READY_STATES = ("ready", "behind_the_scenes")

PROBE_LABELS: dict[str, str] = {
    "ai_key": "AI key",
    "broker": "Broker connected",
    "chart_engine": "Private package on this server",
    "signal_engine": "Private package on this server",
    "srv2_package": "Private package on this server",
    "srv2_settings": "Your bot settings saved",
    "telegram": "Telegram set up",
}

# Places, written once so every row names them the same way.
AI = "Settings › AI"
ALERTS = "Settings › Alerts"
BROKER = "Settings › Broker"
HOST = "Owner host block"
LEGAL = "Owner / legal"
SUPPORT = "Admin › Support"
BUSINESS = "Admin › Users & business"
SAFETY = "Admin › Controls › Safety"


class FlagStatus(NamedTuple):
    state: FlagState
    item: str = ""            # needs_setup: the item; not_built: what is missing; decision: which decision; else a note
    where: str = ""           # where to do it (needs_setup always names one)
    order: str = ""           # the roadmap item that finishes it (not_built always names one)
    probes: tuple[str, ...] = ()


def _ready(note: str = "", where: str = "", probes: tuple[str, ...] = ()) -> FlagStatus:
    return FlagStatus("ready", note, where, "", probes)


def _behind(note: str = "", probes: tuple[str, ...] = ()) -> FlagStatus:
    return FlagStatus("behind_the_scenes", note, "", "", probes)


def _setup(item: str, where: str, probes: tuple[str, ...] = ()) -> FlagStatus:
    return FlagStatus("needs_setup", item, where, "", probes)


def _not_built(missing: str, order: str) -> FlagStatus:
    return FlagStatus("not_built", missing, "", order)


def _decision(which: str, where: str = "") -> FlagStatus:
    return FlagStatus("decision", which, where)


# One entry per flag in `controls.FEATURE_FLAGS` (tests/test_m80_flag_state.py checks both lists match).
FLAG_STATUS: dict[str, FlagStatus] = {
    "ai_copilot": _ready("Answers with the built-in parser; an AI key gives AI answers", AI, ("ai_key",)),
    "marketplace": _decision("The marketplace is the last phase; off until you decide"),
    "public_api": _ready(),
    "backtest_optimizer": _ready(),
    "live_trading": _decision("The one live switch, only on your words: the go-live checklist and two-factor", SAFETY),
    "phase0_paper_only": _behind(),
    "self_signup": _decision("Open sign-up: off for the invite-only beta"),
    "news_feed": _ready(),
    "telegram_inbound": _setup("Telegram bot", ALERTS, ("telegram",)),
    "market_thesis": _decision("Per-symbol scenarios sit close to advice; needs market memory (kept off)"),
    "colour_v2": _ready(),
    "colour_v3": _ready(),
    "context_panel": _ready("A FII / DII source is optional"),
    "options_builder": _ready(),
    "options_builder_saved": _ready(),
    "marketplace_ai_listings": _decision("Part of the marketplace (last phase)"),
    "thesis_stock_targets": _decision("No price targets for single stocks (kept off)"),
    "screener_v2": _ready("Runs on a connected broker or on the stored data"),
    "screener_intrabar": _ready(),
    "screener_builder_u2": _ready(),
    "ai_agent": _setup("AI key", AI, ("ai_key",)),
    "ai_research": _not_built("No screen to start a study or read its results; only the server side and its worker exist", "FN5"),
    "ai_one_key": _ready(),
    "cost_meter": _ready(),
    "broker_book": _ready("Some brokers need your static IP even for these lists"),
    "daily_rhythm": _ready("The Dashboard card works; the messages need Telegram", ALERTS, ("telegram",)),
    "data_hub": _setup("Broker with a live price stream (Upstox or Zerodha)", BROKER, ("broker",)),
    "smart_execution": _ready(),
    "status_page": _ready(),
    "beta_cohort_gate": _decision("Invite codes and the user cap for the closed beta"),
    "vision_byok": _ready("Each user adds their own AI key", AI),
    "vision_byok_v3": _decision("Removed from view (owner ✅ 26 Oct): replaced by the Copilot chart reading; code kept"),
    "broker_app_links": _decision("Kept off until the compliance review"),
    "discipline_engine": _ready(),
    "byob_data_tier": _decision("Data licence: live data only through each user's own broker"),
    "history_import": _setup("Off-site history store", HOST),
    "history_backfill": _behind(),
    "history_intraday": _behind("Records through your own broker session", ("broker",)),
    "chain_history": _behind("Records through your own broker session", ("broker",)),
    "market_store_reads": _behind(),
    "approval_only_entries": _ready(),
    "paper_account": _ready(),
    "risk_by_default": _ready(),
    "vix_gate": _ready(),
    "risk_options": _ready("Settings › Risk limits (options), the scale-out in exits, the not-moving flag and the journal numbers"),
    "screener_gallery": _ready(),
    "screener_vectorized": _behind(),
    "screenql_amw_functions": _ready(),
    "strategy_lab_pine": _ready("Translated and run as a screen; never executed"),
    "signal_language_v2": _ready(),
    "idea_library": _ready(),
    "alerts_stale_guard": _behind(),
    "alerts_reliable_outbox": _behind(),
    "support_bot": _not_built("The help pages it answers from are not complete", "P2-6"),
    "help_centre": _setup("Support WhatsApp number or e-mail", SUPPORT),
    "legal_pages": _decision("The lawyer's text: the legal pages still have open placeholders", LEGAL),
    "screener_breakouts": _ready(),
    "screener_breakouts_bk3": _ready(),
    "screener_breakouts_bk4": _ready(),
    "pa_pack": _ready("The price patterns, the Price patterns screens, the chart layer with Why? and the M templates",
                      "Screener > Price patterns; Charts > Layers > Price patterns; Strategy templates > Price patterns"),
    "wyckoff_pack": _ready("The range reader (Phase A-E and its events), the Wyckoff screens, the chart layer with Why? and the K templates",
                           "Screener > Wyckoff; Charts > Layers > Wyckoff; Strategy templates > Wyckoff"),
    "vsa_pack": _ready("The thirteen readings, the Volume spread screens, the chart layer with Why? and the J templates",
                       "Screener > Volume spread; Charts > Layers > Volume spread; Strategy templates > Volume spread"),
    # Re-audited against the roadmap and the code (M94 merged #972-#982; M97 and M99 merged, #1012-#1036): built and
    # tested, off until the owner decides each flag.
    "intraday_pack": _ready("The intraday screen functions, the intraday scanners, the H templates (how it works, chart overlay, level exit) and the three optional risk tools",
                            "Screener > Intraday; Strategy templates > Intraday"),
    "sd_pack": _ready("The zone detector and states, the Supply & Demand screens, the chart layer, the I templates, the style presets and the Copilot facts",
                      "Screener > Supply & Demand; Charts > Layers; Strategy templates > Supply & Demand"),
    "m99_primitives": _ready("The shared building blocks: bar classes, structure (BOS / CHoCH, regime), Fibonacci levels and price clusters in screens"),
    "screener_breakouts_fitness": _ready(),
    "evidence_context": _ready(),
    "evidence_charts": _ready(),
    "public_status_page": _ready(),
    "live_push": _setup("Broker with a live price stream (Upstox or Zerodha)", BROKER, ("broker",)),
    "market_zones": _ready(),
    "markets_view": _ready("Reads the nightly market data download"),
    "native_app_signin": _setup("NATIVE_APP_ORIGINS on the server and the internal Android build", HOST),
    "mobile_push": _setup("Phone-notification key on the server and the Android app published", HOST),
    # Runner S8: S3-S7 in one stack and PAPER parity with the worker passes (docs/design/RUNNER_PARITY.md). Still OFF by
    # default (DEFAULT_OFF_FLAGS): the owner turns it on.
    "user_runner": _ready("My runner page + the runner program; PAPER parity with AiAlgoDesk's worker checked (S8). Off until you turn it on"),
    "multi_account": _ready("PAPER fan-out; LIVE fan-out only with your LIVE switch"),
    "my_day_card": _ready(),
    "screener_legends": _ready(),
    "screener_board_views": _ready(),
    "scan_auto_paper": _decision("Paper orders from scans without the Approve step"),
    "screener_legends_lg2": _ready(),
    "screener_fundamentals": _decision("A licensed source of company figures (none chosen)"),
    "screener_legends_lg3": _decision("A licensed source of company figures (none chosen)"),
    "scan_then": _ready(),
    "chart_workspace": _ready(),
    "execution_core": _behind(),
    "ladder_evidence": _ready(),
    "experience_levels": _ready(),
    "expiry_checklist": _ready(),
    "screener_copilot": _ready(),
    "screener_venues": _behind(),
    "screener_ownership": _decision("A licensed source of ownership data (none chosen)"),
    "screener_waves": _decision("Wave reading is method content; kept off until the chart reader port"),
    "fib_ew_pack": _ready("The Fibonacci tool and clusters, the rule checklist and invalidation lines, the Fibonacci + Elliott screens, the chart layer with Why? and the L templates",
                          "Screener > Fibonacci + Elliott; Charts > Layers > Fibonacci + Elliott; Strategy templates > Fibonacci + Elliott"),
    "term_margin_pair": _ready("Your broker's margin where it offers one, else a labelled estimate"),
    "term_roll": _ready(),
    "term_strike_area": _ready("Reads the stored areas"),
    "term_whatif": _ready(),
    "terminal_conclusion": _behind("TERM-CON phases C0-C4 (docs/plans/terminal-conclusion-PLAN.md)"),
    "terminal": _ready(),
    "trade_engine": _setup("Private package on the server", HOST, ("signal_engine",)),
    "preopen_charts": _setup("Private package on the server and the signal engine runner settings", HOST),
    "srv2_bot": _setup("Private package on the server and the owner's bot settings", HOST, ("srv2_package", "srv2_settings")),
    "amw_a1_bot": _setup("Private package on the server", HOST),
    "amw_a1_bot_users": _setup("Private package on the server", HOST),
    "amw_vision": _ready("Uses the private package and the vision prompt folder on the server (both installed by the deploy)", HOST),
    "option_fit": _setup("A stored vision reading and the owner's broker session (for the option chain)", BROKER),
    "strategy_templates": _ready(),
    "screener_rankings": _ready(),
    "screener_backtest": _ready(),
    "screener_history": _ready(),
    "portfolio_risk": _ready(),
    "portfolio_risk_caps": _ready(),
    "chart_analyze": _setup("Private package on the server; an AI key with image support", f"{HOST}; {AI}",
                            ("chart_engine", "ai_key")),
    "chart_analyze_strikes": _decision("Strikes next to a setup read close to advice (kept off)"),
    "chart_analyze_share": _decision("Download only, no share link (kept off)"),
    "chart_analyze_hybrid": _decision("Advanced analysis waits for your ✅"),
    "chart_reader": _setup("Private package and the chart-read key on the server", HOST),
    "chart_studies": _ready(),
    "chart_price_action": _ready(),
    "ai_multiview": _ready(),
    "strategy_chart": _behind("SFC phases P1-P6 (docs/plans/strategy-first-chart-PLAN.md)"),
    "chart_trades_layer": _ready(),
    "chart_contracts": _ready("Reads the nightly end-of-day download"),
    "chart_futures_basis": _ready("Reads the nightly end-of-day download"),
    "screener_tx2": _ready(),
    "ui_v2": _ready(),
    "watchlists": _ready(),
    "watchlist_screen": _ready(),
    "decision_tools": _ready(),
    "backtest_models": _ready(),
    "backtest_stored_history": _decision("Other organisations wait for the lawyer on the exchange data terms", LEGAL),
    "screener_etf": _ready(),
    "alerts_whatsapp_dlt": _setup("India DLT registration", LEGAL),
    "growth_v2": _decision("Plans come with payments (last phase)"),
    "alert_webhooks": _ready(),
    "learn": _decision("The lesson text needs the legal review", LEGAL),
    "marketing_site": _decision("Public pages: for the public launch only"),
    "guest_demo": _decision("Public guest view: build the snapshot first (atp.sh guest-demo), then you decide when visitors may look inside", HOST),
    "onboarding_emails": _setup("Platform mailer and the public address", HOST),
    "referrals": _decision("Prices and rewards: you set them before launch", BUSINESS),
    "plan_limits_v2": _decision("Pricing: the limits per plan"),
    "paper_report_card": _ready(),
    "setup_recall": _ready(),
    "read_chart": _ready(),
    "why_no_trade": _ready(),
    "bot_vision_button": _setup("The Vision button: each user's own AI key (and Vision on) for the AI reading; a linked Telegram chat for the photo", AI, ("ai_key",)),
    "copilot_agent": _setup("AI key with tool use", AI, ("ai_key",)),
    "ai_analyst": _setup("AI key with tool use", AI, ("ai_key",)),
    "copilot_memory": _ready("Each user saves his own on Settings › AI", AI),
    "copilot_languages": _setup("AI key with tool use", AI, ("ai_key",)),
    "copilot_ticket": _decision("Ticket preparation: the order said on by default; it ships off until you turn it on"),
    "copilot_watch": _ready("Each user turns on his own alert types with his own numbers", ALERTS),
    # M75 W-2..W-4: the chart, its reading (code annotations) and the AI card work; the plan panel and orders follow (W-6+)
    "copilot_workspace": _ready("Chart, its reading, the AI card and the trade plan panel (preview and Place through the one ticket) in the Copilot"),
    # M75 W-8 / W-9: price-level plans (touch / candle close, his window) and method conditions (his reading area + the
    # reader's rejection candle, BOS / CHoCH) fire once through the ticket
    # M75 W-10: the GTT path is built and tested on a fake broker; a filled GTT becomes a position only through TT-1 (M75Q-9)
    "broker_gtt": _not_built("A filled broker GTT recorded as your position with its exits (the LIVE manual path)", "TT-1"),
    "trigger_plans": _ready("Price-level, area and BOS / CHoCH plans fire once through the order ticket"),
    # M76 MP-0..MP-2, MP-5: the check card, the Warnings switches and the weekly "Warnings you accepted" work; the
    # structure lines (MP-3), risk preview and what-if (MP-4 / MP-6) and the workspace helpers follow
    "trade_warnings": _ready("Each user turns each warning type on or off on Settings › Trade settings › Warnings",
                             "Settings › Trade settings › Warnings"),
    # M77 SX-2..SX-7: Save study (same tab), My studies (Copilot and Journal), PDF / image / CSV / JSON downloads, the
    # studies in "Download my data", and (SX-6) the trade plan, check card, scenarios and similar setups sections work;
    # the structure-only shared copy follows
    "shared_daily_report": _setup("The admin's own AI key and the Shared report symbols setting", "Admin › System › Daily market report"),
    "study_export": _ready("Save study and My studies in the Copilot's chart workspace and the Journal, with the trade plan, check "
                           "card, scenarios and similar setups sections; the shared copy follows (M77 share)"),
    "ai_platform_key": _setup("The platform AI key on the server, each plan's AI budget and the per-user daily cap",
                              f"{HOST}; Admin › Controls › Limits"),
}

_UNKNOWN = FlagStatus("not_built", "Not described in the flag list yet", "", "M80")


def status_for(name: str) -> FlagStatus:
    return FLAG_STATUS.get(name, _UNKNOWN)


def is_not_built(name: str) -> bool:
    return status_for(name).state == "not_built"


def not_built_reason(name: str) -> str:
    entry = status_for(name)
    return f"This feature is not built yet: {entry.item} ({entry.order}). Turning it on would give users nothing."


def fields_for(name: str) -> dict[str, object]:
    """The admin list's fields: `state` (one of STATE_LABELS), its label, `state_reason`, `state_where`, `state_order`
    and the probe ids. The old `status` / `status_label` fields stay as they were (flag_catalog.info_for)."""
    entry = status_for(name)
    return {"state": entry.state, "state_label": STATE_LABELS[entry.state], "state_reason": entry.item,
            "state_where": entry.where, "state_order": entry.order, "probes": list(entry.probes)}


# --- F3: the live checks ---------------------------------------------------------------------------------------------
# Each probe reads only this server's own state for the admin's own organisation. None calls out, none returns or logs
# a key, a token or any part of one: the answer is a bool.

async def _ai_key(session: AsyncSession, user: User) -> bool:
    from app.db.models import AiProviderConfigRecord, UserAiKeyRecord
    own = await session.scalar(select(UserAiKeyRecord.id).where(UserAiKeyRecord.user_id == user.id).limit(1))
    if own is not None:
        return True
    org = await session.scalar(select(AiProviderConfigRecord.id).where(
        AiProviderConfigRecord.tenant_id == user.tenant_id, AiProviderConfigRecord.enabled.is_(True),
        AiProviderConfigRecord.provider != "rule_based", AiProviderConfigRecord.encrypted_api_key.is_not(None)).limit(1))
    return org is not None


async def _broker(session: AsyncSession, user: User) -> bool:
    from app.brokers.connect import CONNECTED, connection_view
    from app.db.models import BrokerCredentialRecord
    records = await session.scalars(select(BrokerCredentialRecord).where(BrokerCredentialRecord.tenant_id == user.tenant_id))
    return any(connection_view(record)["status"] == CONNECTED for record in records)


async def _chart_engine(session: AsyncSession, user: User) -> bool:
    try:   # Runner S6: the runner image has no loader package; absent = not installed, never a crash
        from app.chart_analyze import provider
    except ImportError:
        return False
    return provider.load() is not None


async def _signal_engine(session: AsyncSession, user: User) -> bool:
    try:   # Runner S6: as _chart_engine
        from app.engine_provider import loader
    except ImportError:
        return False
    return loader.load() is not None


async def _srv2_package(session: AsyncSession, user: User) -> bool:
    try:   # Runner S6: as _chart_engine
        from app.srv2bot import loader
    except ImportError:
        return False
    return loader.load() is not None


async def _srv2_settings(session: AsyncSession, user: User) -> bool:
    """At least one symbol's settings row saved on the owner's SRv2 page (the "__...__" rows are the bot-wide ones)."""
    try:
        from app.srv2bot import store
    except ImportError:
        return False
    return any(not key.startswith("__") for key in await store.rows(session))


async def _telegram(session: AsyncSession, user: User) -> bool:
    from app.core import config
    from app.core.enums import AlertChannelType
    from app.db.models import AlertChannelRecord
    if config.ATP_TELEGRAM_BOT_TOKEN:                     # the platform's one-tap bot is set on this server
        return True
    own = await session.scalar(select(AlertChannelRecord.id).where(
        AlertChannelRecord.tenant_id == user.tenant_id, AlertChannelRecord.enabled.is_(True),
        AlertChannelRecord.channel_type == AlertChannelType.TELEGRAM.value).limit(1))
    return own is not None


PROBES: dict[str, Callable[[AsyncSession, User], Awaitable[bool]]] = {
    "ai_key": _ai_key, "broker": _broker, "chart_engine": _chart_engine, "signal_engine": _signal_engine,
    "srv2_package": _srv2_package, "srv2_settings": _srv2_settings, "telegram": _telegram,
}


async def run_probes(session: AsyncSession, user: User, ids: list[str]) -> dict[str, bool]:
    """{probe id: True / False} for each id asked (each probe runs once, whatever the number of flags naming it)."""
    results: dict[str, bool] = {}
    for probe_id in ids:
        if probe_id in PROBES and probe_id not in results:
            results[probe_id] = bool(await PROBES[probe_id](session, user))
    return results


def checks_for(name: str, results: dict[str, bool]) -> list[dict[str, object]]:
    """The ✓ / ✗ lines of one flag: [{id, label, ok}] from `run_probes`'s results."""
    return [{"id": p, "label": PROBE_LABELS[p], "ok": results[p]} for p in status_for(name).probes if p in results]


__all__ = ["FLAG_STATUS", "PROBES", "PROBE_LABELS", "READY_STATES", "STATE_LABELS", "FlagStatus", "checks_for",
           "fields_for", "is_not_built", "not_built_reason", "run_probes", "status_for"]
