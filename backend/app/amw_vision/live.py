"""VISION LIVE (owner order "vision live first"): the AMW A1 vision analyst on the owner's own Telegram chat, NIFTY only.
Flag `amw_vision` (the owner's organisation only). The reads send information; the owner order "automatic trading on the
vision decision" lets a CHECK TRADE_NOW place the plan's trade through app/amw_vision/auto.py in the vision bot's OWN mode
(default PAPER, never the account LIVE switch). Nothing here blocks or changes an order; exits are never blocked (ADR-0004).

The worker runs `loop_forever` (one task): every TICK_SECONDS
- in market hours (AiAlgoDesk's NSE calendar): the watcher (app/amw_vision/watcher.py, code only) on the current plan:
  a / c -> a CHECK read is queued (the entry; a REZ touch alone: one line "Price in REZ - watching 5m candles"); b (and a
  gap d beyond the plan void) -> the plan is BROKEN and a break FULL read is queued at once; another gap d -> BROKEN + a
  note; z / l / v (zone, REZ, line, 15m-degree invalidation / deciding level) -> SUSPECTED ("BREAK? ..."), then CONFIRMED
  on the next closed bar(s) of its own timeframe (a LOCAL read, addendum 7; "FULL read needed" -> a FULL read) or a FALSE
  break (a CHECK read) - owner (confirmed breaks, supersedes VL-Q21); break / LOCAL reads within the owner's break cap,
  then a note + [Vision]; p (addendum 7, the entry watch): a plan-side candle pattern on the last closed 5m bar inside the
  REZ / plan area -> a CHECK read with the event;
- once every trading day at `full_at` (08:00 IST): one FULL read is queued (+ the day's cost total line after it). It is the
  day's only automatic FULL read (owner 9 Dec: the direction comes from it; the reads after it are for the entry);
- a reader task runs the queued reads one at a time (minutes each): FULL / REVISE / CHECK through
  atp_private.amw_vision.run.read with the data of app/amw_vision/supply.py, the daily caps checked before every read.
The webhook (app/amw_vision/inbound.py) only queues reads.
"""
from __future__ import annotations

import asyncio
import dataclasses
import inspect
import logging
from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta
from types import SimpleNamespace
from typing import Any

from app.amw_vision import live_store as S
from app.amw_vision import skip as SK
from app.amw_vision import watcher as W
from app.market_data.calendar import MARKET_OPEN

logger = logging.getLogger(__name__)

FLAG = "amw_vision"
INSTRUMENT = "NIFTY"
SPOT = ("NIFTY 50", "NSE")
TICK_SECONDS = 60.0
GIFT_SNAPSHOT_UNTIL = time(16, 0)   # addendum 4: a GIFT snapshot later than this is no longer "at the NIFTY close"
FEATURE = {"FULL": "amw_vision", "REVISE": "amw_vision", "CHECK": "amw_vision_check"}
PROVIDER = "anthropic"
EST_READ_USD = 1.5
LABEL_TEST, LABEL = "VISION LIVE TEST", "VISION LIVE"
TEST_SESSIONS = 3                 # order step 8: the first 3 sessions are labelled "VISION LIVE TEST"
BUTTONS = {"details": "📋 Details", "approve": "✅ Approve plan", "correct": "✏️ Correct", "reread": "🔄 Re-read now",
           "vision": "👁 Vision", "pause": "⏸ Pause bot"}


def private() -> SimpleNamespace | None:
    """The private package's vision modules (Track A API), or None when it is not installed here."""
    try:
        from atp_private.amw_vision import live as plive
        from atp_private.amw_vision import run as prun
        from atp_private.amw_vision import telegram as ptg
    except ImportError:
        return None
    try:                                     # AMW-CC (order 15): the Claude Code backend; None in an older private package
        from atp_private.amw_vision import claude_code as pcc
    except ImportError:
        pcc = None
    return SimpleNamespace(run=prun, live=plive, tg=ptg, cc=pcc)


# ------------------------------------------------------------------ who / where
async def owner(session: Any) -> tuple[int, Any] | None:
    """(owner tenant id, owner user) while the flag is ON for the owner's organisation; else None."""
    from app.db.models import User
    from app.platform import live_owner, phase0_lock
    from app.platform.controls import flag_enabled
    tid = await phase0_lock.owner_tenant_id(session)
    if tid is None:
        return None
    user = await session.get(User, live_owner.owner_user_id())
    if not live_owner.is_owner(user) or not await flag_enabled(session, FLAG, tid):
        return None
    return tid, user


async def tg_ok(session: Any, tenant_id: int, category: str) -> bool:
    """TG-CAT: may a Vision / engine-read Telegram message of `category` go now (his ticked categories and the
    trading-hours rule, app/alerts/tg_filter)? A failed check never silences him (True)."""
    try:
        from app.alerts import tg_filter
        return await tg_filter.allows(session, tenant_id, category)
    except Exception:  # noqa: BLE001 - the old behaviour: the message goes
        logger.exception("vision live: Telegram choice not read")
        return True


async def telegram_target(session: Any, tenant_id: int) -> tuple[str, str] | None:
    """(bot token, the owner's own chat id) of the organisation's Telegram bot; never another chat."""
    from app.alerts.channels import decrypt_config
    from app.telegram_inbound.service import telegram_channel
    rec = await telegram_channel(session, tenant_id)
    if rec is None or not rec.enabled:
        return None
    cfg = decrypt_config(rec)
    token, chat = getattr(cfg, "bot_token", None), getattr(cfg, "chat_id", None)
    return (str(token), str(chat)) if token and chat else None


async def owner_adapter(session: Any, tenant_id: int, now: datetime) -> Any:
    from app.brokers.token_lifecycle import build_adapter
    from app.market_lake.intraday_history import owner_session
    got = await owner_session(session, tenant_id, now)
    return build_adapter(got[1]) if got is not None else None


def _http_send(fn: Callable, *args: Any, **kw: Any) -> Any:
    import httpx
    with httpx.Client(timeout=120) as http:
        return fn(http, *args, **kw)


TG_API = "https://api.telegram.org/bot{token}/{method}"


def _plain_charts(http: Any, token: str, chat_id: str, charts: list, caption: str, api: str = TG_API) -> dict:
    """Owner 11 Dec ("4 data was there, the charts should come; a missing piece must not collapse everything"): the
    read's own charts WITHOUT marking (drawn before the model call), as one album with the caption on the first."""
    import json as _json
    files = {f"c{i}": (f"{tf}.png", png, "image/png") for i, (tf, png) in enumerate(charts)}
    if len(charts) == 1:
        r = http.post(api.format(token=token, method="sendPhoto"), data={"chat_id": chat_id, "caption": caption},
                      files={"photo": files["c0"]})
    else:
        media = [{"type": "photo", "media": f"attach://c{i}", **({"caption": caption} if i == 0 else {})}
                 for i in range(len(charts))]
        r = http.post(api.format(token=token, method="sendMediaGroup"),
                      data={"chat_id": chat_id, "media": _json.dumps(media)}, files=files)
    body = r.json() if hasattr(r, "json") else {}
    return {"ok": bool(isinstance(body, dict) and body.get("ok")), "message_ids": []}


def failed_read_charts(res: dict, mode: str) -> list:
    """The unmarked charts a failed read still has (its `clean` charts): FULL / REVISE all of them, CHECK / LOCAL the 5m
    chart (as their marked messages do)."""
    clean = [c for c in res.get("clean") or [] if isinstance(c, (tuple, list)) and len(c) == 2 and c[1]]
    if mode in ("CHECK", S.LOCAL):
        clean = [c for c in clean if c[0] == "5m"] or clean[-1:]
    return [tuple(c) for c in clean]


async def send(fn: Callable, *args: Any, **kw: Any) -> Any:
    """A Track A telegram function (synchronous, `http` first) in a thread; a failed send is logged, never raised."""
    try:
        got = await asyncio.to_thread(_http_send, fn, *args, **kw)
    except Exception:  # noqa: BLE001 - a Telegram problem never stops the loop
        logger.exception("vision live: Telegram send failed")
        return {"ok": False}
    if isinstance(got, dict) and not got.get("ok"):          # Telegram answered but refused a part (album or text)
        logger.warning("vision live: Telegram refused %s (sent message ids %s)", getattr(fn, "__name__", "send"),
                       got.get("message_ids"))
    return got


async def keyboard(session: Any, tenant_id: int, plan_id: str | None, chat_id: str, kinds: tuple[str, ...], now: datetime) -> dict:
    """reply_markup with one one-time button per kind (one row)."""
    row = [{"text": BUTTONS[k], "callback_data": await S.mint_button(session, tenant_id, k, plan_id, chat_id, now)} for k in kinds]
    return {"inline_keyboard": [row]}


async def label(session: Any, now: datetime) -> str:
    """VISION LIVE TEST during the first TEST_SESSIONS IST days with a message, VISION LIVE after."""
    got = await S.get(session, "live_days")
    days = [str(d) for d in got] if isinstance(got, list) else []
    today = W.ist(now).date().isoformat()
    if today not in days:
        days.append(today)
        await S.put(session, "live_days", days[-10:])
    return LABEL_TEST if days.index(today) < TEST_SESSIONS else LABEL


# ------------------------------------------------------------------ the watcher tick
async def tick(session_factory: Callable, now: datetime | None = None) -> str | None:
    """One watcher step. Returns what it did (None when the flag is off / no owner)."""
    from app.market_data.calendar import MARKET_CLOSE, family_holidays, is_trading_day, session_status
    now = now or datetime.now(UTC)
    async with session_factory() as s:
        who = await owner(s)
        if who is None:
            return None
        tid, _ = who
        hol = await family_holidays(s, "NSE")
        today = W.ist(now).date()
        w = await S.get(s, "watch") or {}
        if session_status(now, hol, "NSE").is_open:
            done = await _watch(s, tid, now, w)
            await s.commit()
            return done
        if not is_trading_day(today, hol):
            return "idle"
        t = W.ist(now).time()
        if t >= MARKET_CLOSE and w.get("gift_day") == today.isoformat() and w.get("week_sent") != _week_key(today) \
                and _last_session_of_week(today, hol):
            await S.put(s, "watch", {**w, "week_sent": _week_key(today)})
            await s.commit()
            await _week_report(s, tid, today)                 # addendum 5: the weekly reads / cost / time line
            return "week report"
        if t >= MARKET_CLOSE and w.get("gift_day") != today.isoformat():
            # addendum 4: GIFT Nifty at the NIFTY close = the gap baseline of the next 08:00 read (taken once, only near the close)
            await S.put(s, "watch", {**w, "gift_day": today.isoformat()})
            await s.commit()
            if t <= GIFT_SNAPSHOT_UNTIL:
                from app.amw_vision import supply as D
                price, _, bprev = await D.gift_price(s, who[1])
                if price is not None:
                    await S.save_gift(s, today, price, now, bprev)
                    await s.commit()
                    return "GIFT snapshot"
            logger.info("vision live: no GIFT NIFTY snapshot at the close today")
            await alert(s, tid, "gift_snapshot", "GIFT NIFTY not available at the close - the next 08:00 read runs without "
                        "the GIFT gap (GIFT not available).", now)
            return "no GIFT snapshot"
        from app.amw_a1.chart import stored_settings
        ls = S.parse_live(await stored_settings(s, tid) or {})
        try:                                               # AMW-CC: old Claude Code job folders go (once a day, cheap)
            from app.amw_vision import cc_backend as CC
            await CC.maybe_prune(s, now, ls)
        except Exception as exc:  # noqa: BLE001 - the retention never stops the watcher
            await s.rollback()
            logger.warning("vision live: Claude Code job folder prune failed (%s)", exc.__class__.__name__)
        hh, mm = (int(x) for x in ls.full_at.split(":"))
        if t < MARKET_CLOSE and t >= time(hh, mm) and w.get("full_day") != today.isoformat():
            # addendum 4: the day's FULL read at 08:00 IST (replaces the read after the close), with GIFT Nifty's open;
            # addendum 5: skipped (code, no AI) while the current plan still holds
            plan = await S.current_plan(s)
            await S.put(s, "watch", {**w, "full_day": today.isoformat()})
            await s.commit()
            from app.amw_vision import fallback as FB
            try:
                if await FB.state(s) is not None:          # AMW-FALLBACK: the daily FULL read tries the AI again
                    d = {"skip": False, "failed": "the AI read was not available - it is tried again"}
                else:
                    d = await _full_decision(s, who, plan, ls, now, hol)
            except Exception as exc:  # noqa: BLE001 - the check never costs the day its FULL read
                await s.rollback()
                logger.warning("vision live: the 08:00 skip check failed (%s) - the FULL read runs", exc.__class__.__name__)
                d = {"skip": False, "failed": "the skip check could not run"}
            line = SK.skip_line(d)
            logger.info("vision live 08:00 decision: %s [%s]", line, d.get("inputs") or "inputs not gathered")
            if d["skip"]:
                await S.count_skip(s, today)
                await s.commit()
                await _tell(s, tid, line, ("reread",))
                return "pre-open FULL skipped"
            await S.enqueue(s, "FULL", trigger=f"{ls.full_at} pre-open read", event=None, plan_id=(plan or {}).get("id"),
                            now=now, then_total=True)
            await s.commit()
            await _tell(s, tid, line)
            return "pre-open FULL queued"
    return "idle"


async def _tell(s: Any, tid: int, text: str, kinds: tuple[str, ...] = (), category: str = "reads") -> None:
    """One Telegram line from the watcher (no read); nothing when the private package or the chat is missing, or when
    his Telegram choice does not take `category` now (TG-CAT)."""
    if not await tg_ok(s, tid, category):
        return
    P, target = private(), await telegram_target(s, tid)
    if P is None or target is None:
        logger.info("vision live: no Telegram for %r", text)
        return
    token, chat = target
    kb = await keyboard(s, tid, ((await S.current_plan(s)) or {}).get("id"), chat, kinds, datetime.now(UTC)) if kinds else None
    await s.commit()
    await send(P.tg.send_note, token, chat, text, keyboard=kb)


async def alert(s: Any, tid: int, key: str, text: str, now: datetime) -> None:
    """Owner 9 Dec: nothing may stop the system - a missing piece is told on Telegram (once a day per kind) and the work
    goes on; he updates it himself. Never raises."""
    try:
        w = await S.get(s, "watch") or {}
        day = W.ist(now).date().isoformat()
        seen = dict(w.get("alerts") or {})
        if seen.get(key) == day:
            return
        await S.put(s, "watch", {**w, "alerts": {**seen, key: day}})
        await s.commit()
        await _tell(s, tid, text, category="account")
    except Exception as exc:  # noqa: BLE001 - an alert never stops the watcher
        logger.warning("vision live: alert %s not sent (%s)", key, exc.__class__.__name__)
        try:
            await s.rollback()
        except Exception:  # noqa: BLE001
            pass


async def _full_decision(s: Any, who: tuple[int, Any], plan: dict | None, ls: S.LiveSettings, now: datetime,
                         hol: Any) -> dict:
    """Addendum 5: the 08:00 skip decision (skip.decide) with its inputs - the previous NIFTY close (the broker's last
    price before the open, else the watcher's last price), the GIFT implied open (addendum 4 baseline), the read's drawing
    and whether the previous session was an expiry of a traded instrument."""
    from app.amw_vision import supply as D
    from app.instruments import master
    tid, user = who
    if not plan:
        return SK.decide(None, None, now=now, holidays=hol, prev_close=None, implied_open=None, max_age=ls.plan_max_age,
                         after_expiry=ls.full_after_expiry, expiry_yesterday=False)
    w = await S.get(s, "watch") or {}
    prev_close = None
    adapter = await owner_adapter(s, tid, now)
    if adapter is not None:
        try:
            prev_close = float(await adapter.get_ltp_for_symbol(*SPOT))
        except Exception as exc:  # noqa: BLE001 - the watcher's last price stands in
            logger.info("vision live: NIFTY last price not available at the pre-open (%s)", exc.__class__.__name__)
    if prev_close is None and isinstance(w.get("last_price"), (int, float)):
        prev_close = float(w["last_price"])
    implied = None
    gift_last: float | None = None
    gift_change: float | None = None
    if prev_close is not None:
        try:
            price, at, broker_prev = await D.gift_price(s, user)
            gift_last = price
            # AMW-SCN S2: the GIFT move against its own previous close = the quote's price - the broker's previous close of
            # the same quote; the broker gives no previous close (or no price) -> None (not known; never made up)
            if price is not None and broker_prev is not None:
                gift_change = round(price - broker_prev, 2)
            implied = D.gift_input(price, at, await S.gift_before(s, W.ist(now).date()), prev_close).get("implied_open")
        except Exception as exc:  # noqa: BLE001 - GIFT not available: the previous close alone (addendum 5)
            logger.info("vision live: GIFT not available for the 08:00 decision (%s)", exc.__class__.__name__)
    today = W.ist(now).date()
    prev = SK.previous_session(today, hol)
    vs = D.parse_vision(await _raw_settings(s, tid))
    known = [str(x) for x in w.get("expiries") or []]
    for t in vs.trades:
        try:
            ex = await master.expiries(s, t, on_or_after=prev)
        except Exception:  # noqa: BLE001
            await s.rollback()
            ex = []
        known += [e.isoformat() for e in ex[:2]]
    known = sorted(set(known))
    await S.put(s, "watch", {**w, "expiries": [k for k in known if k >= prev.isoformat()]})  # kept: the master drops old ones
    layer = await S.layer_of(s, plan.get("id"))
    d = SK.decide(plan, layer, now=now, holidays=hol, prev_close=prev_close, implied_open=implied,
                  max_age=ls.plan_max_age, after_expiry=ls.full_after_expiry, expiry_yesterday=SK.expiry_was(prev, known),
                  gift_available=gift_last is not None, gift_change=gift_change, gap_points=ls.preopen_gap_points)
    if gift_last is None and prev_close is not None:        # owner 9 Dec: a missing piece is said on Telegram
        d["note"] = "GIFT not available - checked with the previous close alone"
    elif gift_last is not None and gift_change is None and prev_close is not None:   # AMW-SCN S2: said, never made up
        d["note"] = "GIFT previous close not known - the GIFT move was not checked"
    d["inputs"] = SK.inputs_text(prev_close, gift_last, implied, gift_change, ls.preopen_gap_points)
    return d


async def _raw_settings(s: Any, tid: int) -> dict:
    from app.amw_a1.chart import stored_settings
    return await stored_settings(s, tid) or {}


def _week_key(d: Any) -> str:
    y, wk, _ = d.isocalendar()
    return f"{y}-W{wk:02d}"


def _last_session_of_week(d: Any, hol: Any) -> bool:
    """`d` is the week's last trading day (the next trading day falls in another ISO week)."""
    from app.market_data.calendar import is_trading_day
    nxt = d + timedelta(days=1)
    while not is_trading_day(nxt, hol):
        nxt += timedelta(days=1)
    return _week_key(nxt) != _week_key(d)


async def _week_report(s: Any, tid: int, today: Any) -> None:
    """Addendum 5: FULL reads run / skipped, CHECK reads, cost and average time by type, Monday to today."""
    monday = today - timedelta(days=today.weekday())
    days = [monday + timedelta(days=i) for i in range((today - monday).days + 1)]
    await _tell(s, tid, S.week_text(_week_key(today), await S.week(s, days)), category="reports")


async def _watch(s: Any, tid: int, now: datetime, w: dict) -> str:
    plan = await S.current_plan(s)
    if plan is None or plan.get("status") == S.BROKEN or not plan.get("levels"):
        return "no plan to watch"
    adapter = await owner_adapter(s, tid, now)
    if adapter is None:
        await alert(s, tid, "no_broker", "Vision watcher: no broker session - the plan is not watched until the broker "
                    "login is done (it retries every minute).", now)
        return "no broker session"
    try:
        raw = await adapter.get_intraday_candles(SPOT[0], SPOT[1], "1min")
        bars = [W.bar_dict(b) for b in raw or []]
    except Exception as exc:  # noqa: BLE001 - no bars this minute; the next tick tries again
        logger.info("vision live: NIFTY 1-minute bars not available (%s)", exc.__class__.__name__)
        await alert(s, tid, "no_bars", "Vision watcher: NIFTY 1-minute bars not available - closed-bar checks wait, the "
                    "last price is still watched (it retries every minute).", now)
        bars = []
    today = W.ist(now).date()
    bars = [b for b in bars if b["t"].date() == today]
    try:
        ltp = float(await adapter.get_ltp_for_symbol(*SPOT))
    except Exception:  # noqa: BLE001
        ltp = bars[-1]["close"] if bars else None
    first_tick = w.get("gap_day") != today.isoformat() and bool(bars)
    prev = w.get("last_price") if w.get("last_day") and w.get("last_day") != today.isoformat() else None
    prev = prev if prev is not None else plan.get("ref_close")
    scn = bool(W.scenarios_of(plan.get("levels")))
    switched: list[str] = []
    if scn:                                  # AMW-SCN S3: the scenario set first (code, no AI); it replaces b / d below
        switched = await _scenarios(s, tid, plan, bars, now)
        plan = await S.current_plan(s) or plan
    seen = {**plan, "fired": [*(plan.get("fired") or []), "b", "d"]} if scn else plan   # the scenario SLs decide the break
    gone = plan.get("status") == S.BROKEN                  # no scenario left: nothing more to watch on this plan
    evs = [] if gone else W.events(seen, bars_1m=bars, ltp=ltp, now=now, prev_close=prev, first_tick=first_tick)
    w = {**(await S.get(s, "watch") or {}), "last_price": ltp if ltp is not None else w.get("last_price"),
         "last_day": today.isoformat()}
    if first_tick:
        w["gap_day"] = today.isoformat()
    await S.put(s, "watch", w)
    if gone:
        return ",".join(switched)
    for ev in evs:
        if ev["event"] in BREAKS:
            await _on_break(s, tid, plan, ev, now)
        elif ev["event"] == "a" and ev.get("kind") == "rez":       # addendum 7: a REZ touch alone sends no read
            if await S.mark_fired(s, plan["id"], "a"):
                await s.commit()
                await _tell(s, tid, REZ_LINE)
        elif ev["event"] == "t":                                   # owner 10 Dec: the read's own 5m trigger closed
            if ev["item"] not in (plan.get("fired") or []) and \
                    await S.enqueue(s, "CHECK", trigger=ev["text"], event="t", plan_id=plan["id"], now=now) is not None:
                await S.mark_fired(s, plan["id"], ev["item"])
                await s.commit()
                await _tell(s, tid, f"Trigger: {ev['text'][3:]} - checking trigger")
        elif await S.mark_fired(s, plan["id"], ev["event"]):
            await S.enqueue(s, "CHECK", trigger=ev["text"], event=ev["event"], plan_id=plan["id"], now=now)
    judged = await _judge(s, tid, plan["id"], bars, now)
    pats = await _patterns(s, tid, plan["id"], bars, now, judged)
    from app.amw_vision import fallback as FB
    eng = await FB.engine_tick(s, tid, plan, bars, now)    # AMW-FALLBACK: the engine reads each closed bar during the outage
    return ",".join([*switched, *(e["event"] for e in evs), *(j for j in judged if j), *pats, *([eng] if eng else [])]) \
        or "watching"


# ------------------------------------------------------------------ AMW-SCN S3: the instant scenario switch (code, no AI)
BREAK_CAP_SETTING = "Break reads per day"
NO_ACTIVE = "No active plan - re-read running"


def _session_open(plan: dict, bars: list) -> float | None:
    """The session's first open when the session opened after the plan was made (a plan read after the open saw it)."""
    if not bars:
        return None
    first = min(bars, key=lambda b: b["t"])
    t = W.ist(first["t"])
    if (t.hour, t.minute) != (MARKET_OPEN.hour, MARKET_OPEN.minute):
        return None
    made = W.ist(plan["created_at"]) if plan.get("created_at") else None
    return float(first["open"]) if made is None or made < t else None


def _scn(levels: Any, sid: str | None) -> dict | None:
    return next((x for x in W.scenarios_of(levels) if x["id"] == sid), None) if sid else None


def scenario_line(sc: dict) -> str:
    """One scenario in the card: area, trigger, SL, T1 / T2 (only the values it has)."""
    n = W._num
    parts = []
    lo, hi = W._f(sc.get("low")), W._f(sc.get("high"))
    if lo is not None and hi is not None:
        parts.append(f"Area {n(min(lo, hi))}-{n(max(lo, hi))}")
    if sc.get("trigger"):
        parts.append(f"trigger {str(sc['trigger'])[:120]}")
    for k, word in (("sl", "SL"), ("t1", "T1"), ("t2", "T2")):
        v = W._f(sc.get(k))
        if v is not None:
            parts.append(f"{word} {n(v)}")
    return ", ".join(parts)


def switch_text(levels: Any, sw: dict, *, queued: bool, capped: bool) -> str:
    """The plain card text of one switch (the private package's switch_html where it has one)."""
    new = _scn(levels, sw.get("active"))
    head = (f"Scenario {sw['broken']} broken at {W._num(float(sw['price']))} ({sw['why']})" if sw.get("broken")
            else f"Scenario {sw['active']} activated at {W._num(float(sw['price']))} ({sw['why']})")
    lines = []
    if new is not None:
        lines.append(f"{head} -> scenario {new['id']} active: {scenario_line(new)}"
                     if sw.get("broken") else f"{head}: {scenario_line(new)}")
        if new.get("members"):
            lines.append(f"Members: {str(new['members'])[:200]}")
    else:
        lines.append(f"{head} -> {NO_ACTIVE if queued else 'No active plan'}")
    if capped:
        lines.append(f"Break reads for today are used up (setting: {BREAK_CAP_SETTING}).")
    elif queued and new is not None:
        lines.append(f"Break read queued - it confirms or replaces scenario {new['id']}.")
    return "\n".join(lines)


def _plain(html_text: str) -> str:
    import html
    import re
    return html.unescape(re.sub(r"<[^>]+>", "", html_text))


async def _scenarios(s: Any, tid: int, plan: dict, bars: list, now: datetime) -> list[str]:
    """AMW-SCN S3 (contract 3): the scenario switches due now -> the plan row (active, scenarios_broken; no scenario left:
    BROKEN), ONE Telegram card (the last switch, with Approve while the plan is not approved) and, when a scenario broke,
    the BREAK read within the owner's break cap (cap used: the card says so and names the setting)."""
    lv = plan.get("levels") or {}
    sws = W.scenario_switches(plan, bars_1m=bars, now=now, session_open=_session_open(plan, bars))
    if not sws:
        return []
    last = sws[-1]
    state = {**plan, "active": last["active"],
             "scenarios_broken": [*(plan.get("scenarios_broken") or []), *({"id": x["broken"]} for x in sws if x["broken"])]}
    exhausted = last["active"] is None and not W.scenarios_left(lv, state)
    old, new = _scn(lv, W.active_of(lv, plan)), _scn(lv, last["active"])
    keep = new is not None and (old is None or W.scenario_side(old) == W.scenario_side(new))
    got = await S.switch_scenario(s, plan["id"], sws, exhausted=exhausted, keep_approval=keep, at=now)
    if got is None:
        return []
    await s.commit()
    if exhausted:                                          # no scenario left: the plan void (auto-trade point 4), as b
        await _void_exit(s, tid, f"scenario {last.get('broken')} broken - no active plan")
    broke = next((x for x in reversed(sws) if x.get("broken")), None)
    queued = capped = False
    if broke is not None:
        ev = {"event": "s", "kind": "scenario", "level": W._f((_scn(lv, broke["broken"]) or {}).get("sl")),
              "close": broke["price"], "what": f"scenario {broke['broken']} SL", "item": f"scenario:{broke['broken']}",
              "text": f"Scenario {broke['broken']} broken ({broke['why']})",
              "scenario": {"broken": broke["broken"], "active": last["active"], "why": broke["why"],
                           "price": broke["price"], "broken_all": [x["broken"] for x in sws if x.get("broken")]}}
        queued, capped = await _queue_break(s, tid, got, ev, f"{ev['text']} - re-reading", now)
    await _switch_card(s, tid, got, last, queued=queued, capped=capped, now=now)
    return [f"scenario {x['broken'] or '-'}>{x['active'] or 'none'}" for x in sws]


async def _switch_card(s: Any, tid: int, plan: dict, sw: dict, *, queued: bool, capped: bool, now: datetime) -> None:
    if not await tg_ok(s, tid, "reads"):
        return
    P, target = private(), await telegram_target(s, tid)
    if P is None or target is None:
        logger.info("vision live: no Telegram for the scenario switch %s", sw)
        return
    token, chat = target
    lv = plan.get("levels") or {}
    text = switch_text(lv, sw, queued=queued, capped=capped)
    fn = getattr(P.tg, "switch_html", None)
    if callable(fn) and sw.get("broken") and (sw.get("active") or queued):   # the private card; else the plain one
        try:
            got = fn(sw.get("broken"), sw.get("active"), sw.get("price"), sw.get("why"), lv)
            if isinstance(got, str) and got.strip():
                tail = [ln for ln in text.split("\n")[1:] if ln.startswith(("Break read", "Break reads"))]
                text = "\n".join([_plain(got).strip(), *tail])
        except Exception:  # noqa: BLE001 - the plain card goes instead
            logger.exception("vision live: switch_html failed - the plain card is sent")
    lab = await label(s, now)
    if sw.get("active") is None:
        names: tuple[str, ...] = ("vision",)
    else:
        names = ("correct", "vision") if plan.get("approved") else ("approve", "correct", "vision")
    kb = await keyboard(s, tid, plan["id"], chat, names, now)
    await s.commit()
    await send(P.tg.send_note, token, chat, "\n".join(x for x in (lab, text) if x), keyboard=kb)


async def _patterns(s: Any, tid: int, plan_id: str, bars: list, now: datetime, judged: list) -> list[str]:
    """Addendum 7, the entry watch: a plan-side candle pattern completed by the LAST closed 5m bar inside the REZ (or the
    plan area) -> a CHECK read with the event (one per bar; a false break with a pattern = one CHECK carrying both)."""
    plan = await S.current_plan(s)
    if plan is None or plan.get("id") != plan_id or plan.get("status") == S.BROKEN:
        return []
    from app.amw_a1.chart import stored_settings
    from app.amw_vision import patterns as PT
    ls = S.parse_live(await stored_settings(s, tid) or {})
    closed = W.closed_bars(bars, now, W.REZ_MINUTES)
    if not closed:
        return []
    last = closed[-1]["t"].isoformat()                 # only the latest closed 5m bar: no read for an old pattern
    evs = [e for e in W.pattern_events(plan, bars_1m=bars, now=now, thresholds=PT.Thresholds.of(ls.patterns))
           if e["bar"] == last]
    if not evs:
        return []
    ev = evs[-1]
    if not trigger_met(plan, ev.get("close")):        # owner 10 Dec: the read named the close it waits for - no AI read
        await S.mark_fired(s, plan_id, ev["item"])     # for a pattern whose close does not meet it (the trigger watch
        await s.commit()                               # starts the CHECK when a 5m bar closes beyond it)
        logger.info("vision pattern %s: close %s does not meet the trigger - no CHECK", ev["pattern"], ev.get("close"))
        return []
    trigger = f"Pattern: {ev['text']}"
    merged = next((k for k in judged if k and k.startswith("false break")), None)
    if merged:                                     # the false break's CHECK is queued already: it carries the pattern too
        await S.mark_fired(s, plan_id, ev["item"])
        await _amend_check(s, trigger, ev["pattern"])
        await s.commit()
        return ["p"]
    key = await S.enqueue(s, "CHECK", trigger=trigger, event="p", plan_id=plan_id, now=now,
                          pattern={"text": ev["text"], "pattern": ev["pattern"], "bar": ev["bar"], "zone": ev["zone"]})
    if key is None:                                # a CHECK is already waiting: this bar is looked at again next tick
        return []
    await S.mark_fired(s, plan_id, ev["item"])
    await s.commit()
    await _tell(s, tid, f"{trigger} - checking trigger")
    return ["p"]


def trigger_met(plan: dict, close: Any) -> bool:
    """True when the plan has no valid trigger level, or the close meets it (above / below the price)."""
    t = (plan.get("levels") or {}).get("trigger")
    if not isinstance(t, dict) or t.get("close") not in ("above", "below"):
        return True
    try:
        price, c = float(t["price"]), float(close)
    except (KeyError, TypeError, ValueError):
        return True
    return c > price if t["close"] == "above" else c < price


async def _amend_check(s: Any, extra: str, pattern: str) -> None:
    """Adds the pattern to the queued false-break CHECK read (its trigger and event text)."""
    for k, v in await S.rows(s, "q:"):
        if isinstance(v, dict) and v.get("status") == "queued" and v.get("mode") == "CHECK" and v.get("event") == "false_break":
            await S.cas(s, k, lambda o: {**o, "trigger": f"{o.get('trigger')} + {extra}",
                                         "pattern": {"text": f"{o.get('trigger')} + {extra}", "pattern": pattern}}
                        if isinstance(o, dict) and o.get("status") == "queued" else None)
            return


BREAKS = ("b", "d", "z", "l", "v")
REZ_LINE = "Price in REZ - watching 5m candles"
SUSPECT = ("z", "l", "v")          # owner (confirmed breaks): zone / REZ / line / 15m-degree level breaks wait for confirmation


def break_line(ev: dict) -> str:
    """The one line of a break note."""
    return f"BREAK: {ev.get('what') or ev.get('kind')} at {W._num(float(ev['close']))}."


def _immediate(ev: dict) -> bool:
    """The plan void (the daily-degree invalidation): a closed 15m bar beyond (b) or a gap beyond (d) - a FULL read at once
    (addendum 7). The 15m-degree invalidation / deciding levels ("v") wait for confirmation, then a LOCAL read."""
    return ev["event"] == "b" or (ev["event"] == "d" and ev.get("kind") == "invalidation")


async def _on_break(s: Any, tid: int, plan: dict, ev: dict, now: datetime) -> None:
    """Owner (confirmed breaks, supersedes VL-Q21; addendum 7): b / a gap beyond the plan void (invalidation) -> the plan
    is BROKEN and a break FULL read is queued at once; another gap (d) -> BROKEN and a note; a zone / REZ / line / 15m-degree
    level break (z, l, v) -> SUSPECTED: one line "BREAK? <item> <price> - waiting for confirmation", no read (`_judge` decides on later bars)."""
    item = ev.get("item") or ev["event"]
    if ev["event"] in SUSPECT:
        if await S.set_pending(s, plan["id"], item, {"minutes": ev.get("minutes"), "bar_end": ev.get("bar_end"),
                                                      "what": ev.get("what"), "level": ev.get("level")}):
            await s.commit()
            await _tell(s, tid, f"BREAK? {ev.get('what') or item} {W._num(float(ev['close']))} - waiting for confirmation")
        return
    ok = await S.mark_broken(s, plan["id"], ev["event"], ev["kind"], ev["level"], now)
    if ok and item != ev["event"]:
        await S.mark_fired(s, plan["id"], item)
    if not ok:
        return
    await s.commit()
    if _immediate(ev):                                     # the plan void: the open vision trade exits (auto-trade point 4)
        await _void_exit(s, tid, break_line(ev)[:-1])
        await _break_read(s, tid, plan, ev, f"{break_line(ev)[:-1]} - re-reading", now)
    else:
        await _break_note(s, tid, plan, ev, now)


async def _void_exit(s: Any, tid: int, why: str, new_plan: dict | None = None) -> None:
    """Auto-trade point 4: the plan void (BROKEN, or a new plan against the trade) closes the open vision trade when the
    owner setting `exit_on_void` is ON; the result is one Telegram line. A failure here never stops the watcher."""
    from app.amw_a1.chart import stored_settings
    from app.amw_vision import auto as A
    try:
        who = await owner(s)
        if who is None or who[0] != tid:
            return
        line = await A.exit_on_void(s, who[1], await stored_settings(s, tid) or {}, why, new_plan=new_plan)
    except Exception:  # noqa: BLE001 - the position monitor keeps the trade's own exits
        logger.exception("vision auto-trade: exit on void failed")
        return
    if line:
        logger.info("vision auto-trade: %s", line)
        await _tell(s, tid, line)


def _breaks(day: dict) -> int:
    """Break reads used today: break FULL + LOCAL (one cap, owner addendum 7)."""
    return int(day["used"].get(S.BREAK, 0)) + int(day["used"].get(S.LOCAL, 0))


async def _break_read(s: Any, tid: int, plan: dict, ev: dict, line: str, now: datetime, mode: str = "FULL") -> None:
    """A break read (owner's break effort, default medium) within the day's break cap; over the cap: a note with the
    [Vision] button. Only the newest break read waits in the queue. Addendum 7: a confirmed zone / REZ / line / 15m-degree
    level break -> LOCAL; the plan void (daily degree: b, gap d) -> FULL."""
    from app.amw_a1.chart import stored_settings
    ls = S.parse_live(await stored_settings(s, tid) or {})
    day = await S.day(s, W.ist(now).date())
    queued, _ = await _queue_break(s, tid, plan, ev, line, now, mode)
    if not queued:
        await _tell(s, tid, f"{line.split(' - ')[0]}. Daily cap reached: break reads {_breaks(day)}/{ls.break_cap} - "
                            "no automatic read; tap Vision for a CHECK read.", ("vision",))
        return
    await _tell(s, tid, line)


async def _queue_break(s: Any, tid: int, plan: dict, ev: dict, line: str, now: datetime, mode: str = "FULL") -> tuple[bool, bool]:
    """The break read queued within the owner's break cap (no Telegram here): (queued, capped)."""
    from app.amw_a1.chart import stored_settings
    ls = S.parse_live(await stored_settings(s, tid) or {})
    day = await S.day(s, W.ist(now).date())
    if S.break_capped(ls, day["used"]):
        return False, True
    brk = {k: ev.get(k) for k in ("event", "kind", "level", "close", "what", "text", "item")}
    if ev.get("scenario"):                                 # AMW-SCN S4: what broke and what is live now
        brk["scenario"] = dict(ev["scenario"])
    await S.enqueue(s, mode, trigger=line, event=ev["event"], plan_id=plan["id"], now=now, brk=brk)
    await s.commit()
    return True, False


async def _judge(s: Any, tid: int, plan_id: str, bars: list, now: datetime) -> list[str]:
    """Owner (confirmed breaks): the suspected zone / REZ / line breaks judged on the closed bars of their own timeframe:
    confirmed -> "BREAK confirmed: <item> - re-reading" and a LOCAL read (addendum 7); a close back inside first -> "False break:
    <item> - checking trigger", the item stays valid, and a CHECK read (a possible reversal trigger after the sweep)."""
    plan = await S.current_plan(s)
    if plan is None or plan.get("id") != plan_id or not plan.get("pending"):
        return []
    from app.amw_a1.chart import stored_settings
    ls = S.parse_live(await stored_settings(s, tid) or {})
    out = []
    for r in W.confirm(plan, bars_1m=bars, now=now, confirm_bars=ls.break_confirm_bars):
        ok = r["outcome"] == "confirmed"
        if not await S.resolve_pending(s, plan_id, r["item"], confirmed=ok, judged_at=r["bar_end"]):
            continue
        await s.commit()
        if ok:
            kind = "l" if r["item"].startswith("line:") else ("v" if r["item"].startswith("level:") else "z")
            ev = {"event": kind, "kind": "confirmed break",
                  "level": r["level"], "close": r["close"], "what": r["what"], "item": r["item"],
                  "text": f"BREAK confirmed: {r['what']} (close {W._num(float(r['close']))})"}
            await _break_read(s, tid, plan, ev, f"BREAK confirmed: {r['what']} - re-reading", now, mode=S.LOCAL)
            out.append("confirmed")
        else:
            line = f"False break: {r['what']} - checking trigger"
            await S.enqueue(s, "CHECK", trigger=line, event="false_break", plan_id=plan_id, now=now)
            await s.commit()
            await _tell(s, tid, line)
            out.append("false break")
    return out


async def _break_note(s: Any, tid: int, plan: dict, ev: dict, now: datetime) -> None:
    if not await tg_ok(s, tid, "reads"):
        return
    P, target = private(), await telegram_target(s, tid)
    if P is None or target is None:
        return
    from app.amw_a1.chart import stored_settings
    ls = S.parse_live(await stored_settings(s, tid) or {})
    token, chat = target
    lab = await label(s, now)
    tail = (f"Plan BROKEN. The next FULL read runs at {ls.full_at} IST." if ev["event"] in ("b", "d")
            else "The plan stays; this zone / line is no longer watched.")
    text = "\n".join(x for x in (lab, break_line(ev), tail) if x)
    kb = await keyboard(s, tid, plan["id"], chat, ("vision",), now)
    await s.commit()
    await send(P.tg.send_note, token, chat, text, keyboard=kb)


# ------------------------------------------------------------------ the reads
def _takes(fn: Callable, name: str) -> bool:
    try:
        return name in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


def read_settings(P: SimpleNamespace, ls: S.LiveSettings) -> Any:
    """run.Settings with the owner's CHECK effort when he set one (the package's default otherwise)."""
    base = P.run.Settings()
    if ls.effort_check:
        try:
            base = dataclasses.replace(base, effort_check=ls.effort_check)
        except (TypeError, ValueError):
            logger.info("vision live: this private package has no effort_check setting - its default is used")
    if not ls.zoom_5m:                               # addendum 6: the owner turned the 5m zoom off
        try:
            base = dataclasses.replace(base, zoom_tfs=())
        except (TypeError, ValueError):
            logger.info("vision live: this private package has no zoom_tfs setting - its default is used")
    return base


async def _meter(s: Any, user: Any, mode: str, trigger: str, res: dict) -> None:
    """The read against the owner's own key caps (llm_calls, billed_to_user_key). FULL / REVISE rows are `amw_vision`
    (the Conclusion panel's vision reading), CHECK rows `amw_vision_check`."""
    import json

    from app.ai.metering import log_call
    from app.ai.providers import Completion
    if not res.get("calls"):
        return
    u = res.get("usage") or {}
    result = Completion(text="", input_tokens=u.get("input_tokens", 0), output_tokens=u.get("output_tokens", 0),
                        cache_read_tokens=u.get("cache_read", 0), cache_write_tokens=u.get("cache_write", 0),
                        model=res.get("model") or "", provider=PROVIDER)
    await log_call(s, tenant_id=user.tenant_id, user_id=user.id, feature=FEATURE[mode], provider=PROVIDER,
                   model=res.get("model") or "", prompt_version=res.get("prompt_version"),
                   system=f"amw vision prompt {res.get('prompt_version')}", user=f"{INSTRUMENT} {mode} {trigger}"[:200],
                   response=json.dumps(res.get("json"), ensure_ascii=False) if res.get("json") is not None else None,
                   status="ok" if res.get("ok") else f"error: {res.get('note') or res.get('status')}"[:300],
                   result=result, cost_usd=float(res.get("cost_usd") or 0.0), billed_to_user_key=True)


async def _trade_block(s: Any, user: Any, adapter: Any, vs: Any, t: str, now: datetime, vix: float | None,
                       expiry: Any = None) -> dict:
    """A trade instrument's last price and chain with its volatility facts (as the proof run); a missing part is None."""
    from app.amw_vision import supply as D
    today = W.ist(now).date()
    cd, _ = await D.chain(s, adapter, t, vs.rule_for(t), today, expiry=expiry)
    daily: list = []
    if cd is not None:
        try:
            got, _, _ = await D.candles(s, user, adapter, t, now)
            daily = got.get("1d") or []
        except Exception:  # noqa: BLE001 - its daily bars only feed HV ("not given" without them)
            await s.rollback()
    cd = await D.with_vol(s, adapter, user.tenant_id, t, cd, daily, now, vix)
    return {"instrument": t, "last_price": (cd or {}).get("underlying_ltp"), "chain": cd}


async def build_data(s: Any, user: Any, adapter: Any, vs: Any, candles: dict, mode: str, plan: dict | None,
                     now: datetime) -> tuple[dict, dict]:
    """(data for run.read, {instrument: chain}) - FULL / REVISE: no chain; CHECK: the chosen instrument's chain at the
    chosen expiry (auto-trade answers), vol facts; no expiry found -> NIFTY + trade chains as before."""
    from app.amw_a1.chart import stored_settings
    from app.amw_vision import supply as D
    from app.me.trade_settings import saved_values
    from app.workers.amw_a1_bot import bot_values
    raw = await stored_settings(s, user.tenant_id) or {}
    settings = D.owner_settings(await saved_values(user, s), bot_values(raw), vs.method)
    ls = S.parse_live(raw)                                  # addenda 2-3: the relevance range is his setting (input + filter)
    settings.update(relevance_multiplier=ls.relevance_multiplier, relevance_pct=ls.relevance_pct,
                    sr_tolerance_pct=ls.sr_tolerance_pct)       # owner 11 Dec (8f): the S/R "same level" tolerance
    last = (candles.get(D.TRADING_TF) or [{}])[-1].get("close")
    data: dict = {"chain": None, "settings": settings, "horizon": D.horizon(vs), "track": await D.track_items(s, INSTRUMENT),
                  "read_last": last, "trades": []}
    if mode == "FULL" and W.ist(now).time() < MARKET_OPEN:        # addendum 4: the pre-open read gets GIFT Nifty
        price, at, bprev = await D.gift_price(s, user)
        snap = await S.gift_before(s, W.ist(now).date())
        data["gift"] = D.gift_input(price, at, snap, last, bprev)
        # owner VL-Q20 choice C: which session is the broker's GIFT "previous close"? Keep it beside the 15:30 snapshot
        # (data only; the read uses the snapshot gap, choice A)
        check = {"at": now.isoformat(), "last": price, "broker_prev_close": bprev, "snapshot": (snap or {}).get("price"),
                 "snapshot_at": (snap or {}).get("at"), "snapshot_broker_prev_close": (snap or {}).get("broker_prev_close")}
        await S.put(s, f"giftcheck:{W.ist(now).date().isoformat()}", check)
        logger.info("vision live GIFT check: %s", check)
    chains: dict = {}
    if mode == "CHECK":
        from app.amw_vision import auto as A
        vix = await D.india_vix(adapter)
        # owner (auto-trade answers): ONE trade - the CHECK read gets only the chosen instrument's chain at the chosen
        # expiry (NIFTY current / SENSEX current / NIFTY next weekly by the real expiry dates and his cut-off)
        choice = await A.chosen_expiry(s, now, A.parse_auto(raw).expiry_cutoff)
        data["choice"] = choice
        if choice is not None and choice[0] != INSTRUMENT:
            b = await _trade_block(s, user, adapter, vs, choice[0], now, vix, expiry=choice[1])
            data["trades"].append(b)
            chains[choice[0]] = b["chain"]
            return data, chains
        cd, _ = await D.chain(s, adapter, INSTRUMENT, vs.rule_for(INSTRUMENT), W.ist(now).date(),
                              expiry=choice[1] if choice is not None else None)
        cd = await D.with_vol(s, adapter, user.tenant_id, INSTRUMENT, cd, candles.get("1d") or [], now, vix)
        chains[INSTRUMENT] = cd
        data["chain"] = cd
        data["read_last"] = (cd or {}).get("underlying_ltp") or last
        if choice is not None:
            return data, chains
        for t in [x for x in vs.trades if x != INSTRUMENT]:
            try:
                b = await _trade_block(s, user, adapter, vs, t, now, vix)
            except Exception as exc:  # noqa: BLE001 - a missing trade instrument is "not given"; the read goes on
                await s.rollback()
                logger.info("vision live: trade instrument %s not available (%s)", t, exc.__class__.__name__)
                b = {"instrument": t, "last_price": None, "chain": None}
            data["trades"].append(b)
            chains[t] = b["chain"]
        data["chain"] = cd
        data["read_last"] = (cd or {}).get("underlying_ltp") or last
    return data, chains


CHECK_DROP = ("draw", "report_mr", "card_mr", "details_mr")   # the plan handed to CHECK without its drawing and texts (cost)


def trim_plan(obj: Any) -> Any:
    return {k: v for k, v in obj.items() if k not in CHECK_DROP} if isinstance(obj, dict) else obj


async def margins_for(s: Any, adapter: Any, res: dict, chains: dict, settings_lots: Any) -> dict:
    """The broker's basket margin of each option block of the answer (data only; nothing is placed), as the proof run."""
    from app.amw_vision import supply as D
    out: dict = {}
    for i, p in enumerate(((res.get("json") or {}).get("q") or {}).get("plans") or []):
        opts = [(INSTRUMENT, i, p.get("option") or {})]
        opts += [(t, f"{i}:{t}", ((p.get("options") or {}).get(t) or {})) for t in chains if t != INSTRUMENT]
        for ti, key, o in opts:
            cd = chains.get(ti)
            if not cd or not isinstance(o, dict) or not o.get("legs"):
                continue
            lots = o.get("lots") if isinstance(o.get("lots"), int) else (settings_lots or 1)
            out[key] = await D.margin(s, adapter, ti, D.as_date(cd.get("expiry")), o.get("legs") or [], int(lots), cd.get("lot_size"))
    return out


async def run_job(session_factory: Callable, key: str, job: dict, now: datetime | None = None) -> str:
    """Runs one queued read end to end. Returns its final status (done | capped | skipped | failed)."""
    from app.ai import byok
    from app.amw_a1.chart import stored_settings
    from app.amw_vision import supply as D
    from app.amw_vision.proof import _context
    now = now or datetime.now(UTC)
    mode = str(job.get("mode") or "").upper()
    trigger = str(job.get("trigger") or "")
    P = private()
    async with session_factory() as s:
        who = await owner(s)
        target = await telegram_target(s, who[0]) if who else None
        if mode == S.LOCAL and P is not None and not hasattr(P.live, "full_needed"):   # an older private package
            logger.info("vision live: this private package has no LOCAL read - a break FULL read runs")
            mode = "FULL"
        if who is None or target is None or P is None or mode not in S.JOB_MODES:
            why = "flag off / no owner" if who is None else ("no Telegram chat" if target is None else
                                                              ("private package not installed" if P is None else "unknown mode"))
            await S.finish(s, key, "skipped", why)
            await s.commit()
            logger.warning("vision live %s read skipped (%s): %s", mode or "?", trigger, why)   # no Telegram here: the log says why
            return "skipped"
        tid, _ = who
        token, chat = target
        reads_ok = await tg_ok(s, tid, "reads")          # TG-CAT: the read notes follow his Telegram choice

        async def tsend(fn: Callable, *a: Any, **k: Any) -> None:
            if reads_ok:
                await send(fn, *a, **k)

        async def ttotal(*a: Any) -> None:
            if reads_ok:
                await total_line(*a)
        raw = await stored_settings(s, tid) or {}
        vs, ls = D.parse_vision(raw), S.parse_live(raw)
        today = W.ist(now).date()
        day = await S.day(s, today)

        async def note(text: str, status: str, kinds: tuple[str, ...] = ()) -> str:
            kb = await keyboard(s, tid, (plan or {}).get("id"), chat, kinds, now) if kinds else None
            await S.finish(s, key, status, text)
            await s.commit()
            await tsend(P.tg.send_note, token, chat, text, keyboard=kb)
            if job.get("then_total"):
                await ttotal(s, P, token, chat, today, ls)
            return status

        plan = await S.current_plan(s)
        from app.amw_vision import fallback as FB
        outage = await FB.state(s)
        if outage is not None and mode == "CHECK":         # AMW-FALLBACK: the engine answers the entry check (no AI cost)
            return await FB.engine_check(s, P, tid=tid, user=who[1], token=token, chat=chat, plan=plan, job=job, key=key,
                                         now=now, raw=raw)
        if outage is not None and mode in ("REVISE", S.LOCAL):   # D3: the next AI read is a FULL read
            if mode == "REVISE":
                await FB.keep_revise(s, job.get("correction"))
            mode = "FULL"
        brk = job.get("break") if mode in ("FULL", S.LOCAL) and isinstance(job.get("break"), dict) else None   # addendum 3
        pat = job.get("pattern") if mode == "CHECK" and isinstance(job.get("pattern"), dict) else None   # addendum 7
        if brk is not None and S.break_capped(ls, day["used"]):
            return await note(f"Daily cap reached: break reads {_breaks(day)}/{ls.break_cap} - this read did not "
                              f"run ({trigger}). Tap Vision for a CHECK read.", "capped", ("vision",))
        if brk is None and S.capped(ls, day["used"], mode):
            return await note(f"Daily cap reached: {mode} {day['used'][mode]}/{ls.caps.get(mode, 0)} - this {mode} read did not "
                              f"run ({trigger}).", "capped")
        if mode in ("REVISE", "CHECK", S.LOCAL) and plan is None:
            return await note(f"No plan yet - the {mode} read did not run; a FULL read runs after the close.", "skipped")
        # AMW-CC (order 15), the ONE seam: which backend answers this read. The job's own `backend` (the proof) is honoured
        # for the owner only - run_job runs for the owner's organisation only (`who`), and backend_for guards it again.
        over = job.get("backend")
        backend = S.backend_for(dataclasses.replace(ls, backend=over) if over in S.BACKENDS else ls, True)
        if backend == S.CLAUDE_CODE and getattr(P, "cc", None) is None:   # never the API in its place
            logger.warning("vision live %s read skipped: Claude Code backend not installed", mode)
            return await note(f"Vision {mode} read did not run: Claude Code backend not installed.", "skipped")
        if backend != S.API:                               # no Anthropic key and no own-key spend check for these
            user, adapter, client, problem = await _context(s, now, with_client=False)
            if problem:
                return await note(f"Vision {mode} read did not run: {problem}.", "skipped")
            if backend == S.ENGINE:                        # the engine read only (no AI)
                return await FB.fallback(s, P, tid=tid, user=user, token=token, chat=chat, mode=mode, job=job, key=key,
                                         plan=plan, kind="engine", reason="vision_backend = engine", now=now,
                                         label=await label(s, now), raw=raw)
        else:
            user, adapter, client, problem = await _context(s, now)
            if problem and user is not None and client is None:   # no AI key connected: the AI is unavailable (auth)
                return await FB.fallback(s, P, tid=tid, user=user, token=token, chat=chat, mode=mode, job=job, key=key,
                                         plan=plan, kind="auth", reason=problem, now=now, label=await label(s, now), raw=raw)
            if problem:
                return await note(f"Vision {mode} read did not run: {problem}.", "skipped")
            allowed, why = await byok.byok_allowed(s, user.id, PROVIDER, now=now, estimate_usd=EST_READ_USD)
            if not allowed and why in (byok.REASON_DAILY_CAP, byok.REASON_MONTHLY_CAP):
                # owner 8 Dec / 9 Dec (fix 1, 7): the vision reads are limited by the vision caps (FULL 1 / REVISE 3 / CHECK 4
                # a day, or none while his caps are off) - never by the own-key spend cap (default $1 a day < one read); the
                # spend is still metered and shown on every message (OPEN_QUESTIONS VL-Q1)
                logger.info("vision live %s read: own-key %s - the vision caps limit these reads", mode, why)
                allowed = True
            if not allowed:
                return await note(f"Vision {mode} read did not run: {why}.", "skipped")
        candles, as_of, notes = await D.candles(s, user, adapter, INSTRUMENT, now)
        if not candles:
            return await note(f"Vision {mode} read did not run: no closed NIFTY bars ({'; '.join(notes[:2])}).", "skipped")
        data, chains = await build_data(s, user, adapter, vs, candles, mode, plan, now)
        corr = await S.correction(s, job.get("correction")) if mode == "REVISE" else None
        hist = await S.history(s, skip_key=job.get("correction") if mode == "REVISE" else None)
        kw: dict = {"client": client, "settings": read_settings(P, ls), "data": data, "mode": mode,
                    "history": hist, "typical_move": ls.typical_move}
        if mode in ("REVISE", "CHECK", S.LOCAL):
            kw["plan"] = trim_plan(plan.get("json")) if mode == "CHECK" else plan.get("json")
        if mode in ("CHECK", S.LOCAL):
            kw["plan_status"] = S.check_status(plan)
        if mode == S.LOCAL and _takes(P.run.read, "previous_layer"):   # owner 10 Dec: the earlier marking is kept
            kw["previous_layer"] = ((await S.layer_of(s, plan["id"])) or {}).get("tfs") or {}
        if pat is not None and _takes(P.run.read, "break_event"):   # addendum 7: the candle-pattern event in the CHECK
            kw["break_event"] = pat
        if mode == "REVISE":
            kw["correction"] = corr
        if _takes(P.run.read, "review"):                    # owner 11 Dec (v2.9 0b): independent review before Telegram
            kw["review"] = ls.review_on
        if brk is not None:                                 # addendum 3: the break as input, at the owner's break effort
            if _takes(P.run.read, "break_event"):
                kw["break_event"], kw["effort"] = brk, ls.effort_break
                if isinstance(brk, dict) and brk.get("scenario") and plan:   # AMW-SCN S4: re-plan from the stored set
                    kw["plan"] = plan.get("json")
            else:
                logger.info("vision live: this private package takes no break event - a plain FULL read runs")
        await s.commit()                                    # no transaction held open through a read of several minutes
        from app.amw_vision import cc_backend as CC
        if backend == S.CLAUDE_CODE:                        # AMW-CC: Claude Code on the VPS (the owner's Claude plan)
            ccs = CC.settings_of(ls)
            ckw = {k: v for k, v in kw.items() if k != "client"}

            def model_read() -> dict:
                return P.cc.read(INSTRUMENT, candles, as_of, read_id=CC.job_folder(key), cc=ccs, drill=job.get("drill"), **ckw)
        else:
            def model_read() -> dict:
                return P.run.read(INSTRUMENT, candles, as_of, **kw)

        async def meter(r: dict) -> None:                   # the own-key meter is the API key's only (AMW-CC: not the plan)
            if backend == S.API:
                await _meter(s, user, mode, trigger, r)
        res = await asyncio.to_thread(model_read)
        kind = FB.error_kind(res)
        if kind in FB.TRANSIENT:                           # AMW-FALLBACK: a busy / unreachable AI gets one retry
            logger.warning("vision live %s read: %s (%s) - one retry", mode, kind, FB.reason_of(res))
            await meter(res)
            await asyncio.sleep(FB.RETRY_PAUSE_SECONDS)
            res = await asyncio.to_thread(model_read)
            kind = FB.error_kind(res)
        await meter(res)
        if backend == S.CLAUDE_CODE:                        # AMW-CC: duration, turns, usage, skill version, job folder
            try:
                await CC.record(s, key, res)
            except Exception:  # noqa: BLE001 - the record never costs the read
                logger.exception("vision live: the Claude Code run record failed")
        counted = S.LOCAL if mode == S.LOCAL else (S.BREAK if brk is not None else mode)
        day = await S.count_read(s, today, counted, float(res.get("cost_usd") or 0.0), float(res.get("seconds") or 0.0),
                                 uses_cap=bool(res.get("ok"))) if res.get("calls") else day   # owner 11 Dec: a failed read keeps the cap
        if kind is not None:                               # AMW-FALLBACK: the AI is unavailable - the engine read stands in
            await s.commit()
            got = await FB.fallback(s, P, tid=tid, user=user, token=token, chat=chat, mode=mode, job=job, key=key, plan=plan,
                                    kind=kind, reason=FB.reason_of(res), now=now, label=await label(s, now), raw=raw)
            if job.get("then_total"):
                await ttotal(s, P, token, chat, today, ls)
            return got
        if res.get("ok") and outage is not None:           # the first read that works again: "AI read is back"
            await FB.recovered(s, P, token=token, chat=chat, now=now)
        rv = res.get("review") if isinstance(res.get("review"), dict) else None
        if backend == S.CLAUDE_CODE:                        # AMW-CC: "Claude plan: n reads, m min" - no $ cost
            cost_line = CC.cost_line(res, day, ls)
        elif rv is not None and _takes(P.tg.cost_text, "review_usd"):   # owner 11 Dec: "read $x + review $y"
            cost_line = P.tg.cost_text(float(res.get("cost_usd") or 0.0), day["cost"], dict(day["used"]), S.shown_caps(ls),
                                       review_usd=float(rv.get("cost_usd") or 0.0))
        else:
            cost_line = P.tg.cost_text(float(res.get("cost_usd") or 0.0), day["cost"], dict(day["used"]), S.shown_caps(ls))
        if rv is not None:                                  # owner 11 Dec (7): analyst answer, findings, final answer kept
            logger.info("vision live %s review: %s | review %.0f s, fix %.0f s, $%.2f", mode, rv.get("line"),
                        float(rv.get("review_seconds") or 0), float(rv.get("fix_seconds") or 0), float(rv.get("cost_usd") or 0))
            await S.save_review(s, key, mode=mode, review=rv, final=res.get("json"), now=now)
        if brk is not None:                                 # addendum 3: latency and cost of each break read
            cap = ls.break_cap if ls.caps_on else "∞"
            cost_line += f" · {counted} {_breaks(day)}/{cap} · read {float(res.get('seconds') or 0) / 60:.1f} min"
            logger.info("vision live %s break read (%s): %.0f s, $%.2f, effort %s", counted, trigger,
                        float(res.get("seconds") or 0), float(res.get("cost_usd") or 0), ls.effort_break)
        lab = await label(s, now)
        if not res.get("ok"):                        # Track A sends a failed read as its one-line note + cost line + keyboard
            logger.warning("vision live %s read failed: %s | %s", mode, res.get("note") or res.get("status"),
                           " || ".join(str(x) for x in (res.get("log") or []))[:2000])   # the attempts' reasons, for the owner's log check
            kb = await keyboard(s, tid, (plan or {}).get("id"), chat, ("vision",) if mode == "CHECK" else ("reread",), now)
            await S.finish(s, key, "failed", str(res.get("note") or res.get("status") or "")[:200])
            if pat is not None:                            # addendum 7: the pattern event's CHECK gave no answer
                await S.count_pattern(s, today, str(pat.get("pattern") or "?"), None)
            await s.commit()
            plain = failed_read_charts(res, mode)
            if plain:                                      # owner 11 Dec: the charts still come, unmarked, then the note
                await tsend(_plain_charts, token, chat, plain, f"{lab + ' · ' if lab else ''}{mode} charts - not marked "
                           "(the read failed)", getattr(P.tg, "API", TG_API))
            if mode == "CHECK":
                await tsend(P.tg.send_check, token, chat, res, plan_status=S.check_status(plan), trigger=trigger,
                           cost_line=cost_line, label=lab, keyboard=kb, margins=None)
            else:
                await tsend(P.tg.send_read, token, chat, res, mode=mode, plan_status=S.NOT_REVIEWED, cost_line=cost_line,
                           label=lab, keyboard=kb, margins=None)
            if job.get("then_total"):
                await ttotal(s, P, token, chat, today, ls)
            return "failed"
        why_full = P.live.full_needed(res["json"]) if mode == S.LOCAL else None
        if why_full:                                       # addendum 7: "FULL read needed" -> a FULL read within the caps
            await S.finish(s, key, "done", "FULL read needed")
            await S.enqueue(s, "FULL", trigger=f"{trigger} - FULL read needed", event=str((brk or {}).get("event") or ""),
                            plan_id=plan["id"], now=now, brk=brk)
            await s.commit()
            await tsend(P.tg.send_note, token, chat, f"LOCAL read: {why_full} - a FULL read runs.\n{cost_line}")
            return "done"
        if mode in ("FULL", "REVISE", S.LOCAL):
            last = data.get("read_last")
            levels = {**P.live.plan_levels(res["json"]), **(res.get("watch") or {})}   # addendum 3: drawn zones / lines
            old_layer = await S.layer_of(s, plan["id"]) if mode == S.LOCAL and plan else None
            if mode == S.LOCAL:                            # the daily / 1h degree was not re-read: its levels stay watched
                levels = {**(plan.get("levels") or {}), **levels}
            plan = await S.save_plan(s, obj=res["json"], mode=mode, levels=levels,     # owner 10 Dec: LOCAL updates the plan
                                     ref_close=float(last) if last is not None else None, now=now,
                                     update=plan if mode == S.LOCAL else None)
            if isinstance(res.get("layer"), dict):         # order "terminal waves": the chart layer draws what Telegram drew
                tfs = {**((old_layer or {}).get("tfs") or {}), **res["layer"]}   # LOCAL: the 1D / 1h drawing stays
                await S.save_layer(s, plan["id"], tfs, now)
            names = ("details", "correct") if plan.get("approved") else ("details", "approve", "correct")
            kb = await keyboard(s, tid, plan["id"], chat, names, now)   # owner fix 1 (6); 10 Dec: no Approve on an approved plan
            await S.finish(s, key, "done")
            await s.commit()
            await tsend(P.tg.send_read, token, chat, res, mode=mode, plan_status=S.check_status(plan), cost_line=cost_line,
                       label=lab, keyboard=kb)
            await _void_exit(s, tid, f"new {mode} plan against the trade", new_plan=res["json"])
        else:
            if pat is not None:                            # addendum 7: per pattern event, the CHECK answer
                act = ((res.get("json") or {}).get("decision") or {}).get("action") if isinstance(res.get("json"), dict) else None
                await S.count_pattern(s, today, str(pat.get("pattern") or "?"), str(act or "?"))
            if isinstance(res.get("layer"), dict):         # owner 10 Dec: the terminal shows what the latest read drew
                drawn = {tf: x for tf, x in res["layer"].items()   # (a timeframe the CHECK drew nothing on keeps its drawing)
                         if isinstance(x, dict) and any(x.get(k) for k in ("labels", "lines", "zones", "levels"))}
                if drawn:
                    old = await S.layer_of(s, plan["id"])
                    await S.save_layer(s, plan["id"], {**((old or {}).get("tfs") or {}), **drawn}, now)
            margins = await margins_for(s, adapter, res, chains, data["settings"].get("lots"))
            names = ("details", "correct", "vision") if plan.get("approved") else ("approve", "correct", "vision")
            kb = await keyboard(s, tid, plan["id"], chat, names, now)   # owner 10 Dec: no Approve on an approved plan
            await S.finish(s, key, "done")
            await s.commit()
            await tsend(P.tg.send_check, token, chat, res, plan_status=S.check_status(plan), trigger=trigger,
                       cost_line=cost_line, label=lab, keyboard=kb, margins=margins)
            if hasattr(P.live, "trigger_of"):              # owner 10 Dec: the CHECK's trigger_level is the one watched now
                await S.set_trigger(s, plan["id"], P.live.trigger_of(res.get("json")), now)
                await s.commit()
            # owner order "automatic trading on the vision decision": TRADE_NOW -> the plan's trade, in the vision bot's
            # OWN mode (default PAPER, never the account LIVE switch); every action is one Telegram line
            from app.amw_vision import auto as A
            lots = (data.get("settings") or {}).get("lots")
            lines = await A.on_check(s, user, answer=res.get("json"), plan=plan, raw_settings=raw,
                                     choice=data.get("choice"), now=now, quotes=adapter, job_key=key,
                                     calc=res.get("mismatch") if isinstance(res.get("mismatch"), dict) else None,
                                     pattern=pat, lots=int(lots) if isinstance(lots, int) and not isinstance(lots, bool) else None,
                                     review=rv)
            await s.commit()
            for ln in lines:
                logger.info("vision auto-trade: %s", ln)
                pk = await keyboard(s, tid, plan["id"], chat, ("pause",), now) if ln.startswith("ENTRY placed") else None
                await s.commit()
                if await tg_ok(s, tid, "trades"):         # TG-CAT: an entry / exit line is a trading message
                    await send(P.tg.send_note, token, chat, ln, keyboard=pk)
        if job.get("then_total") and reads_ok:
            await total_line(s, P, token, chat, today, ls)
        return "done"


async def total_line(s: Any, P: SimpleNamespace, token: str, chat: str, today: Any, ls: S.LiveSettings) -> None:
    """The one daily cost total line, after the close."""
    d = await S.day(s, today)
    from app.amw_vision import cc_backend as CC
    text = CC.total_text(d, ls) or (f"Vision today: {d['reads']} reads, total ${d['cost']:.2f} · "   # AMW-CC: plan minutes
                                    f"{S.caps_line(d['used'], S.shown_caps(ls))}")
    who = await owner(s)
    if who is not None:                                    # auto-trade: the day's vision trades + the track record
        from app.amw_vision import auto as A
        try:
            await A.track_closed(s, who[0])
            await s.commit()
            got = await A.day_summary(s, who[0], today)
        except Exception:  # noqa: BLE001 - the cost line still goes
            logger.exception("vision auto-trade: day summary failed")
            got = None
        if got:
            text += "\n" + got
    await send(P.tg.send_note, token, chat, text)


async def drain(session_factory: Callable) -> int:
    """Runs the queued reads one at a time until none is left. Returns how many ran."""
    n = 0
    while True:
        async with session_factory() as s:
            got = await S.claim_next(s)
            await s.commit()
        if got is None:
            return n
        key, job = got
        try:
            status = await run_job(session_factory, key, job)
            logger.info("vision live: %s read %s -> %s", job.get("mode"), key, status)   # every read's result in the worker log
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - one failed read never stops the queue
            logger.exception("vision live: %s read failed", job.get("mode"))
            async with session_factory() as s:
                await S.finish(s, key, "failed", f"{exc.__class__.__name__}"[:200])
                await s.commit()
                who = await owner(s)
                if who is not None:                         # owner 9 Dec: said on Telegram; the plan and the watcher go on
                    await alert(s, who[0], f"read_failed:{job.get('mode')}:{key}",
                                f"Vision {job.get('mode')} read stopped ({exc.__class__.__name__}) - the current plan and the "
                                "watcher go on. Tap Re-read now for a new read.", datetime.now(UTC))
        n += 1


async def loop_forever(session_factory: Callable) -> None:
    """The worker's background task: the watcher every TICK_SECONDS and a reader task that drains the queue."""
    reader: asyncio.Task | None = None
    recovered = False
    while True:
        if private() is None:               # the private package is not installed here: no database access at all
            await asyncio.sleep(TICK_SECONDS)
            continue
        try:
            if not recovered:
                async with session_factory() as s:
                    if await owner(s) is not None:
                        await S.recover_and_prune(s, datetime.now(UTC))
                        await s.commit()
                        recovered = True
            if recovered:
                await tick(session_factory)
                if reader is None or reader.done():
                    reader = asyncio.get_running_loop().create_task(drain(session_factory))
        except asyncio.CancelledError:
            if reader is not None and not reader.done():
                reader.cancel()
            raise
        except Exception as exc:  # noqa: BLE001 - the vision never stops the worker
            logger.exception("vision live step failed")
            try:
                async with session_factory() as s:
                    who = await owner(s)
                    if who is not None:
                        await alert(s, who[0], f"step:{exc.__class__.__name__}", f"Vision watcher step failed "
                                    f"({exc.__class__.__name__}) - it retries every minute.", datetime.now(UTC))
            except Exception:  # noqa: BLE001 - the alert itself never stops the loop
                logger.warning("vision live: the step alert could not be sent")
        await asyncio.sleep(TICK_SECONDS)


__all__ = ["FLAG", "private", "owner", "telegram_target", "tick", "run_job", "drain", "loop_forever", "keyboard", "label"]
