"""OPT-FIT P2: the Conclusion panel's "Option structures" section (flag `option_fit`, OFF; the owner's organisation only).

Input = the vision decision (order 16 point 6): the latest stored AMW vision answer of the read instrument (NIFTY), the
live option chain of the Terminal's symbol (NIFTY, or a trade instrument such as SENSEX, whose levels come from the
NIFTY read by the ratio of the two current prices - order 16 point 3) and the owner's own settings (lots, IV threshold,
strike rule, allowed structures). option_fit ranks the fitting structures; the cross-check compares the vision's own
option trade with them (order 16 point 7).

Read only: no order, no Telegram, no AI call (the answer is the stored one). Lines are data in plain words; legs travel
as structured rows for the "Open in Options Builder" drawer, never as signal text.
"""
from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.option_fit import check as C
from app.option_fit import fit as F
from app.option_fit import vision as V

log = logging.getLogger(__name__)

FLAG = "option_fit"
KEY = "option_structures"
TITLE = "Option structures"
SOURCE = "Vision reading + option chain (your settings)"
READ_INSTRUMENT = "NIFTY"
# the stored vision answers, newest first: the live analyst's rows (when its sends are approved) and the proof runs
VISION_FEATURES = ("amw_vision", "amw_vision_proof")

NOTES = {
    "symbol": "Option structures are built for NIFTY and its trade instruments only.",
    "answer": "No vision reading is stored yet.",
    "broker": "No broker session now: the option chain is not available.",
    "chain": "The option chain is not available right now.",
    "ratio": "The NIFTY and {sym} prices are not both available: the levels cannot be mapped.",
}


def _money(x: float | None) -> str:
    return "open" if x is None else f"₹{abs(x):,.0f}"


def structure_line(i: int, r: Mapping[str, Any]) -> str:
    m = r.get("metrics") or {}
    net = m.get("net_per_lot")
    parts = [f"{i}. {r['structure']}"]
    if isinstance(net, (int, float)):
        parts.append(f"{'credit' if net >= 0 else 'debit'} {_money(net)} per lot")
    parts.append("max profit " + ("open" if m.get("unlimited_profit") else _money(m.get("max_profit_per_lot"))))
    parts.append("max loss " + ("open" if m.get("unlimited_loss") else _money(m.get("max_loss_per_lot"))))
    be = m.get("breakevens") or []
    if be:
        parts.append("breakeven " + " / ".join(f"{b:,.0f}" for b in be))
    p = m.get("prob_itm_sold")
    probs = [v for v in (p or {}).values() if isinstance(v, (int, float))] if isinstance(p, Mapping) else []
    if probs:
        parts.append(f"sold strike in the money at expiry {max(probs) * 100:.0f}%")
    parts.append(f"fits {r.get('matches')} of {r.get('views', 3)}")
    return " · ".join(parts)


def head_line(res: Mapping[str, Any]) -> tuple[str, str]:
    """(text, tone) of the facts line: direction, IV state, days to expiry, event."""
    v = (res.get("view") or {}).get("direction")
    iv = res.get("iv_state") or {}
    pct = iv.get("percentile")
    iv_txt = "IV percentile not given" if pct is None else f"IV {pct:.0f} percentile ({'high' if iv.get('high') else 'low'})"
    d = res.get("dte") or {}
    dte = "days to expiry not given" if d.get("sessions") is None else f"{d['sessions']} session(s) to expiry"
    ev = res.get("event_before_expiry")
    ev_txt = "event before expiry: " + ("not given" if ev is None else "yes" if ev else "no")
    dir_txt = {"up": "direction up", "down": "direction down", "none": "no direction (range)"}.get(str(v), "no direction decided")
    tone = {"up": "up", "down": "down"}.get(str(v), "neutral")
    return " · ".join([dir_txt, iv_txt, dte, ev_txt]) + ".", tone


def _plain(text: str) -> str:
    """The cross-check's own words with the module name said plainly."""
    return text.replace("option_fit's", "the method fit's").replace("option_fit", "the method fit")


def when(at: datetime | None) -> str | None:
    """A stored time as the panel says it (IST, '27 Oct 10:10')."""
    from app.market_data.calendar import IST
    return None if at is None else at.astimezone(IST).strftime("%d %b %H:%M")


def check_lines(cross: Mapping[str, Any]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    vis = cross.get("vision") or {}
    if cross.get("method_ok") and cross.get("calc_ok"):
        out.append((f"Vision's structure {vis.get('structure')}: same structure, strikes and numbers as the method fit.", "neutral"))
    else:
        if cross.get("method_mismatch"):
            out.append(("Method mismatch: " + _plain(str(cross["method_mismatch"])) + ".", "warn"))
        for c in cross.get("calc_mismatch") or []:
            out.append(("Calc mismatch: " + _plain(str(c)) + ".", "warn"))
    if cross.get("approve_structure"):
        who = "the vision's structure" if cross.get("approve") == "vision" else "the method fit's first structure"
        out.append((f"Approve would take {who}: {cross['approve_structure']}.", "neutral"))
    return out


def builder(symbol: str, legs: list[Mapping[str, Any]], chain: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The Options Builder hand-off (frontend fno/basketModel.ts BuilderHandoff) for one structure's legs."""
    ch = chain or {}
    spot = ch.get("underlying_ltp")
    strikes = sorted({float(r["strike"]) for r in ch.get("rows") or [] if r.get("strike") is not None})
    steps = [b - a for a, b in zip(strikes, strikes[1:]) if b > a]
    if not legs or not isinstance(spot, (int, float)) or not legs[0].get("lot_size"):
        return None
    return {"underlying": symbol, "spot": float(spot), "step": min(steps) if steps else None,
            "lot_size": int(legs[0]["lot_size"]), "near_expiry": legs[0].get("expiry"), "next_expiry": None,
            "legs": [{k: g.get(k) for k in ("direction", "option_type", "strike", "premium", "lots", "lot_size", "expiry", "iv")}
                     for g in legs]}


def build_section(res: Mapping[str, Any], cross: Mapping[str, Any], *, symbol: str, as_of: str | None,
                  read_at: str | None, scaled_from: str | None = None, chain: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The section (pure): facts line, one line per ranked structure, the cross-check lines; the ranked rows (legs,
    metrics, why) and the cross-check ride along for the drawer."""
    from app.conclusion import sections as S
    text, tone = head_line(res)
    lines = [S.line(text, tone=tone, kind="data", source=SOURCE, as_of=as_of)]
    ranked = list(res.get("structures") or [])
    for i, r in enumerate(ranked, 1):
        lines.append(S.line(structure_line(i, r), kind="data", source=SOURCE, as_of=as_of))
    if not ranked:
        why = "; ".join(str(x.get("reason")) for x in (res.get("left_out") or [])[:1]) or "nothing fits"
        lines.append(S.line(f"No structure fits now: {why}.", kind="data", source=SOURCE, as_of=as_of))
    for t, tn in check_lines(cross):
        lines.append(S.line(t, tone=tn, kind="data", source=SOURCE, as_of=as_of))
    if res.get("lots") is None:
        lines.append(S.line("Lots are not set in your settings: totals are not shown.", tone="warn", kind="data",
                            source=SOURCE, as_of=as_of))
    note_parts = [f"Vision reading of {read_at}." if read_at else None,
                  f"{symbol} levels mapped from the NIFTY reading by the price ratio {scaled_from}." if scaled_from else None,
                  "Information only: built from the reading and your settings; the decision is yours."]
    sec = S.section(KEY, TITLE, SOURCE, as_of=as_of, lines=lines, note=" ".join(p for p in note_parts if p))
    sec["structures"] = [{"structure": r["structure"], "legs": r["legs"], "metrics": r["metrics"], "matches": r["matches"],
                          "views": r.get("views", 3), "why": r.get("why") or [], "builder": builder(symbol, r["legs"], chain)}
                         for r in ranked]
    sec["left_out"] = list(res.get("left_out") or [])
    sec["cross_check"] = dict(cross)
    return sec


def vision_option(plan: Mapping[str, Any] | None, symbol: str) -> Mapping[str, Any] | None:
    """The vision's own option trade for this symbol: the plan's `option` for the read instrument, its
    `options[symbol]` for a trade instrument."""
    if not plan:
        return None
    if symbol == READ_INSTRUMENT:
        o = plan.get("option")
    else:
        o = (plan.get("options") or {}).get(symbol)
    return o if isinstance(o, Mapping) else None


async def latest_answer(session: AsyncSession, tenant_id: int, instrument: str = READ_INSTRUMENT
                        ) -> tuple[dict[str, Any] | None, datetime | None]:
    """The newest stored vision answer (JSON) of `instrument` in this organisation, with when it was stored."""
    from app.db.models import LlmCallRecord as R
    rows = (await session.execute(
        select(R.response_text, R.created_at, R.user_text)
        .where(R.tenant_id == tenant_id, R.feature.in_(VISION_FEATURES), R.status == "ok", R.response_text.is_not(None))
        .order_by(R.created_at.desc()).limit(20))).all()
    for text, at, user_text in rows:
        if not str(user_text or "").upper().startswith(instrument.upper()):
            continue
        try:
            got = json.loads(text or "")
        except (TypeError, ValueError):
            continue
        if isinstance(got, dict):
            return got, at
    return None, None


async def _visible(session: AsyncSession, user: Any) -> bool:
    from app.platform import controls
    from app.workers.amw_a1_bot import owner_tenant
    if not await controls.flag_enabled(session, FLAG, user.tenant_id):
        return False
    return (await owner_tenant(session)) == user.tenant_id


CACHE_SECONDS = 60           # the panel refreshes often; the broker chain is read at most once a minute per symbol
_cache: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}


async def section(session: AsyncSession, user: Any, symbol: str, now: datetime) -> dict[str, Any] | None:
    """The section for the Terminal's symbol, or None when it is off (flag off, not the owner's organisation)."""
    if not await _visible(session, user):
        return None
    key = (user.tenant_id, symbol.strip().upper())
    hit = _cache.get(key)
    t = now.timestamp()
    if hit is not None and 0 <= t - hit[0] < CACHE_SECONDS:
        return hit[1]
    sec = await _build(session, user, symbol, now)
    if sec is not None and sec.get("status") == "ok":
        _cache[key] = (t, sec)
    return sec


@dataclass
class Computed:
    """One option_fit read for a symbol: what the panel shows and what the bot proposes (P3 parity: one computation)."""
    symbol: str
    result: dict[str, Any]
    cross: dict[str, Any]
    chain: Mapping[str, Any]
    stored_at: datetime | None
    scaled: str | None = None
    levels: Any = None                  # P4: the reading's levels as used (invalidation, first projection; scaled)


async def compute(session: AsyncSession, tenant_id: int, symbol: str, now: datetime,
                  answer: Mapping[str, Any] | None = None, expiry: Any = None) -> Computed | str:
    """The option_fit result for `symbol` from the organisation's newest vision reading (or the given `answer`: the vision
    auto-trade's CHECK answer), the live chain (the owner's broker session) and the owner's own settings; else the NOTES
    key that says what is missing."""
    from app.amw_a1.chart import stored_settings
    from app.amw_vision import supply as D
    from app.market_data.calendar import IST
    from app.market_lake.intraday_history import owner_session
    from app.me.trade_settings import saved_values
    from app.workers.amw_a1_bot import bot_values

    sym = symbol.strip().upper()
    raw = await stored_settings(session, tenant_id) or {}
    vs = D.parse_vision(raw)
    if sym != READ_INSTRUMENT and sym not in vs.trades:
        return "symbol"
    stored_at: datetime | None = now
    if answer is None:
        answer, stored_at = await latest_answer(session, tenant_id)
    if answer is None:
        return "answer"
    got = await owner_session(session, tenant_id, now)
    if got is None:
        return "broker"
    from app.brokers.token_lifecycle import build_adapter
    adapter = build_adapter(got[1])
    today = now.astimezone(IST).date()
    cd, _problem = await D.chain(session, adapter, sym, vs.rule_for(sym), today,
                                 **({"expiry": expiry} if expiry is not None else {}))   # the vision auto-trade's choice
    if not cd:
        return "chain"
    vix = await D.india_vix(adapter)
    cd = await D.with_vol(session, adapter, tenant_id, sym, cd, [], now, vix)
    owner = got[0]                       # the owner's own saved settings (lots, width), as the vision proof reads them
    settings = F.settings_from(D.owner_settings(await saved_values(owner, session), bot_values(raw), vs.method))
    inp, idx = V.fit_input(answer, chain=cd or {}, settings=settings, as_of=now)
    scaled = None
    if sym != READ_INSTRUMENT:
        read_cd, _ = await D.chain(session, adapter, READ_INSTRUMENT, vs.rule_for(READ_INSTRUMENT), today)
        read_last = (read_cd or {}).get("underlying_ltp")
        trade_last = (cd or {}).get("underlying_ltp")
        if not read_last or not trade_last:
            return "ratio"
        inp = replace(inp, levels=V.scale(inp.levels, read_last, trade_last))
        scaled = f"{float(trade_last) / float(read_last):.4f}"
    res = F.fit(inp)
    plans = [p for p in ((answer.get("q") or {}).get("plans") or []) if isinstance(p, Mapping)]
    plan = plans[idx] if idx is not None and idx < len(plans) else None
    cross = C.cross_check(vision_option(plan, sym), res)
    return Computed(symbol=sym, result=res, cross=cross, chain=cd or {}, stored_at=stored_at, scaled=scaled, levels=inp.levels)


def note_for(key: str, symbol: str) -> str:
    return NOTES[key].format(sym=symbol.strip().upper()) if key == "ratio" else NOTES[key]


async def _build(session: AsyncSession, user: Any, symbol: str, now: datetime) -> dict[str, Any] | None:
    from app.conclusion import sections as S
    got = await compute(session, user.tenant_id, symbol, now)
    if isinstance(got, str):
        return S.na(KEY, TITLE, SOURCE, note_for(got, symbol))
    return build_section(got.result, got.cross, symbol=got.symbol, as_of=now.isoformat(),
                         read_at=when(got.stored_at), scaled_from=got.scaled, chain=got.chain)

