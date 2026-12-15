"""VISION LIVE: the owner's Telegram buttons and replies (called from app/telegram_inbound/service.py). The owner's own
chat only (the bot's main chat, the owner account as sender), flag `amw_vision` ON for his organisation. The webhook only
queues reads; the worker runs them (app/amw_vision/live.py). Nothing here places, blocks or changes an order.

Buttons (one-time nonce + HMAC, live_store.claim_button): [Approve plan] -> the plan APPROVED; [Correct] -> his next text
or photo (caption optional) within the window is the correction -> REVISE queued; [Re-read now] -> FULL queued;
[Vision] and /vision -> CHECK queued (event e). A voice note answers "voice not set up yet".
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from app.amw_vision import live_store as S

logger = logging.getLogger(__name__)

MAX_PHOTO_BYTES = 10 * 1024 * 1024
VOICE_TEXT = "Voice is not set up yet - type the correction, or send a photo of your chart (caption optional)."
COMMAND = "/vision"


def is_vision_callback(data: str) -> bool:
    return str(data or "").startswith(S.CALLBACK_PREFIX)


async def _owner_here(session: Any, tenant: Any, cfg: Any, chat_id: str, from_id: str) -> bool:
    """The flag is ON for this organisation, it is the owner's organisation, the chat is the bot's main chat and the
    sender acts as the owner account."""
    from app.amw_vision import live
    from app.platform import live_owner
    from app.telegram_inbound.service import actor_for_sender
    who = await live.owner(session)
    if who is None or who[0] != tenant.id or str(chat_id) != str(cfg.chat_id):
        return False
    actor = await actor_for_sender(session, tenant.id, cfg, from_id, chat_id)
    return live_owner.is_owner(actor)


async def _queue(session: Any, tenant_id: int, mode: str, *, trigger: str, event: str | None, plan_id: str | None,
                 now: datetime, correction_key: str | None = None) -> str:
    """Queues a read unless today's cap is already used up. Returns the reply line."""
    from app.amw_a1.chart import stored_settings
    from app.amw_vision.watcher import ist
    ls = S.parse_live(await stored_settings(session, tenant_id) or {})
    day = await S.day(session, ist(now).date())
    if S.capped(ls, day["used"], mode):
        return f"Daily cap reached: {mode} {day['used'][mode]}/{ls.caps.get(mode, 0)} - not queued."
    key = await S.enqueue(session, mode, trigger=trigger, event=event, plan_id=plan_id, now=now, correction_key=correction_key)
    return f"{mode} read queued - it takes a few minutes." if key else f"A {mode} read is already queued."


async def on_callback(session: Any, tenant: Any, cfg: Any, callback: dict, chat_id: str, from_id: str, *, client: Any = None,
                      now: datetime) -> dict:
    from app.audit.log import write_audit_log
    from app.telegram_inbound.service import _call, reply
    data = str(callback.get("data") or "")
    if not await _owner_here(session, tenant, cfg, chat_id, from_id):
        await write_audit_log(session, tenant.id, None, "telegram_callback_rejected", f"vision button from chat {chat_id}")
        await session.commit()
        await _call(cfg, "answerCallbackQuery", {"callback_query_id": callback.get("id"), "text": "This button is not valid here."}, client)
        return {"handled": "vision", "reply": None}
    row, why = await S.claim_button(session, tenant.id, data, chat_id, now)
    text = why
    if row is not None:
        kind, plan_id = row.get("kind"), row.get("plan_id") or None
        if kind == "approve":
            text = await S.approve(session, plan_id or "", now)
        elif kind == "correct":
            from app.amw_a1.chart import stored_settings
            ls = S.parse_live(await stored_settings(session, tenant.id) or {})
            await S.put(session, "await", {"plan_id": plan_id, "until": (now + timedelta(minutes=ls.correct_window_minutes)).isoformat()})
            text = (f"Send your correction within {ls.correct_window_minutes} min: type it, or send a photo of your chart "
                    "(caption optional).")
        elif kind == "reread":
            text = await _queue(session, tenant.id, "FULL", trigger="owner pressed Re-read now", event=None, plan_id=plan_id, now=now)
        elif kind == "vision":
            text = await _queue(session, tenant.id, "CHECK", trigger="e: owner pressed Vision", event="e", plan_id=plan_id, now=now)
        elif kind == "pause":                              # auto-trade: [Pause bot] = the vision strategy kill switch
            from app.amw_vision import auto as A
            from app.amw_vision import live as L
            who = await L.owner(session)
            text = (await A.pause(session, who[1]) if who is not None and who[0] == tenant.id
                    else "No owner account here - not paused.")
        elif kind == "details":
            body = await details_text(session, plan_id)
            await session.commit()
            await _call(cfg, "answerCallbackQuery", {"callback_query_id": callback.get("id"), "text": "Details"}, client)
            await reply(cfg, chat_id, body, client, parse_mode="HTML")
            return {"handled": "vision", "reply": body}
        else:
            text = "This button is not valid here."
    await session.commit()
    await _call(cfg, "answerCallbackQuery", {"callback_query_id": callback.get("id"), "text": text[:190]}, client)
    await reply(cfg, chat_id, text, client, parse_mode=None)
    return {"handled": "vision", "reply": text}


async def details_text(session: Any, plan_id: str | None) -> str:
    """[Details] (owner fix 1, 6): the plan's details tables (the model's details_mr, drawn by the private package) as
    Telegram HTML; a plan that is no longer the current one, or no private package, answers in one line."""
    import html

    from app.amw_vision.live import private
    cur = await S.current_plan(session)
    if cur is None or not plan_id or cur.get("id") != plan_id:
        return "This plan is no longer the current one - no details."
    if cur.get("source") == "engine":                     # AMW-FALLBACK: the engine read has no details tables
        from app.amw_vision import fallback as FB
        return FB.details_text(cur)
    P = private()
    obj = cur.get("json") if isinstance(cur.get("json"), dict) else {}
    if P is not None and hasattr(P.tg, "details_html"):
        return str(P.tg.details_html(obj))[:4000]
    return html.escape(str(obj.get("details_mr") or "No details in this read."))[:4000]


async def _photo(cfg: Any, message: dict, client: Any) -> tuple[bytes | None, str | None]:
    """The largest size of the message's photo (or an image sent as a file), downloaded through getFile."""
    import httpx

    from app.telegram_inbound.service import TELEGRAM_API, _call
    photos = message.get("photo") or []
    doc = message.get("document") or {}
    file_id = photos[-1].get("file_id") if photos else (doc.get("file_id") if str(doc.get("mime_type", "")).startswith("image/") else None)
    if not file_id:
        return None, None
    got = await _call(cfg, "getFile", {"file_id": file_id}, client)
    path = (got.get("result") or {}).get("file_path") if got.get("ok") else None
    if not path or int((got.get("result") or {}).get("file_size") or 0) > MAX_PHOTO_BYTES:
        return None, None
    own = client is None
    http = client or httpx.AsyncClient(timeout=30)
    try:
        r = await http.get(f"{TELEGRAM_API}/file/bot{cfg.bot_token}/{path}")
        if r.status_code != 200 or len(r.content) > MAX_PHOTO_BYTES:
            return None, None
        body = r.content
    except httpx.HTTPError:
        return None, None
    finally:
        if own:
            await http.aclose()
    low = path.lower()
    media = "image/png" if low.endswith(".png") else "image/webp" if low.endswith(".webp") else "image/jpeg"
    return body, (doc.get("mime_type") if not photos and doc.get("mime_type") else media)


async def on_message(session: Any, tenant: Any, cfg: Any, message: dict, chat_id: str, from_id: str, *, client: Any = None,
                     now: datetime) -> dict | None:
    """The owner's /vision, a voice note, or his correction after [Correct]. None = not a vision message (the normal
    Telegram handling goes on)."""
    from app.telegram_inbound.service import reply
    text = str(message.get("text") or message.get("caption") or "").strip()
    is_voice = bool(message.get("voice") or message.get("audio") or message.get("video_note"))
    is_photo = bool(message.get("photo")) or str((message.get("document") or {}).get("mime_type", "")).startswith("image/")
    is_cmd = text.split(" ")[0].split("@")[0].lower() == COMMAND if text.startswith("/") else False
    aw = await S.get(session, "await")
    waiting = isinstance(aw, dict) and (S.parse_at(aw.get("until")) or now) > now
    if not (is_voice or is_cmd or (waiting and (is_photo or (text and not text.startswith("/"))))):
        return None
    if not await _owner_here(session, tenant, cfg, chat_id, from_id):
        return None
    if is_voice:
        answer = VOICE_TEXT
    elif is_cmd:
        plan = await S.current_plan(session)
        answer = await _queue(session, tenant.id, "CHECK", trigger="e: owner sent /vision", event="e",
                              plan_id=(plan or {}).get("id"), now=now)
    else:
        image, media = await _photo(cfg, message, client) if is_photo else (None, None)
        if is_photo and image is None and not text:
            answer = "Could not download the photo - send it again, or type the correction."
        else:
            key = await S.save_correction(session, plan_id=aw.get("plan_id"), text=text or None, image=image, media_type=media, now=now)
            await S.put(session, "await", None)
            from app.amw_vision import fallback as FB
            out = await FB.state(session)
            if out is not None:                            # AMW-FALLBACK: kept for the next AI read; its REVISE waits
                await FB.keep_revise(session, key)
                answer = (f"Correction saved - it will be used by the next AI read ({FB.plain(out.get('kind'))} now). "
                          "The REVISE read runs when the AI read is back.")
            else:
                answer = "Correction saved. " + await _queue(session, tenant.id, "REVISE", trigger="owner correction",
                                                             event=None, plan_id=aw.get("plan_id"), now=now, correction_key=key)
    await session.commit()
    await reply(cfg, chat_id, answer, client, parse_mode=None)
    return {"handled": "vision", "reply": answer}


__all__ = ["is_vision_callback", "on_callback", "on_message", "VOICE_TEXT"]
