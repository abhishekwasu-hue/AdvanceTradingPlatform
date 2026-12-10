"""Z6: `/api/journal/*` - the trader's own journal, behaviour tags and discipline score (behind `discipline_engine`).

Personal: every route reads and writes only the logged-in trader's rows; another user's trade or tag answers 404,
exactly like one that does not exist. Read-only towards trading: nothing here places, changes or blocks an order.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.core.rate_limit import user_rate_limit
from app.db.models import JournalTagRecord, User
from app.db.session import get_session
from app.journal import FLAG, entries, importer, service
from app.journal import settings as journal_settings
from app.journal import trade_chart as trade_chart_view
from app.journal.review import advice_in as review_advice_in
from app.journal.settings import COMPONENT_TAGS, RANGES, TAGS, DisciplineSettings, SettingsError
from app.platform.controls import require_flag

router = APIRouter(prefix="/api/journal", tags=["journal"])

WEEK_PATTERN = r"^\d{4}-W\d{2}$"


async def _flag(session: AsyncSession, user: User) -> None:
    await require_flag(session, FLAG, user.tenant_id)


def _settings_payload(s: DisciplineSettings) -> dict[str, Any]:
    return {"settings": s.to_dict(), "defaults": DisciplineSettings().to_dict(), "ranges": {k: list(v) for k, v in RANGES.items()},
            "components": {k: list(v) for k, v in COMPONENT_TAGS.items()}, "tags": list(TAGS)}


@router.get("/settings")
async def get_settings(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """The trader's thresholds and score weights, the documented defaults and each number's allowed range."""
    await _flag(session, user)
    return _settings_payload(await journal_settings.load(session, user))


@router.put("/settings")
async def put_settings(body: dict[str, Any], user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Changes some settings (keys not sent keep their value). 422 names the first bad key."""
    await _flag(session, user)
    try:
        saved = await journal_settings.save(session, user, body)
    except SettingsError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _settings_payload(saved)


def _week_or_422(week: str | None) -> str | None:
    if week is None:
        return None
    try:
        service.week_bounds(week)
    except service.WeekError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return week


@router.get("/week")
async def journal_week(week: str | None = Query(default=None, pattern=WEEK_PATTERN), user: User = Depends(get_current_user),
                       session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """One IST week of the trader's journal (default: this week): every trade's plan vs execution, fills, costs,
    MAE / MFE, holding time, chart references, Greeks at entry for options, its behaviour tags - and the week's
    discipline score with its components. Detectors run on every read, so new trades and changed settings show at once."""
    await _flag(session, user)
    data = await service.refresh_week(session, user, _week_or_422(week))
    tags_by_trade: dict[int, list[JournalTagRecord]] = {}
    for tag in data["tags"]:
        tags_by_trade.setdefault(tag.trade_id, []).append(tag)
    s: DisciplineSettings = data["settings"]
    # M62 JN-2: the trader's own layer (his tags, checklist, attachments, the plan as recorded) on every entry, and his
    # manual (outside-AiAlgoDesk) trades of the week beside them - those never count in the discipline score (no detector
    # reads them).
    manual = await entries.manual_in(session, user, data["start"], data["end"])
    refs = [entries.Ref(trade=t) for t in data["trades"]] + [entries.Ref(manual=m) for m in manual]
    files = await entries.attachments_of(session, user, refs)
    timeframes = await entries.deployment_timeframes(session, data["trades"])
    return {"week": data["week"], "start": data["start"].isoformat(), "end": data["end"].isoformat(),
            "entries": [entries.trade_payload(t, data["entries"].get(t.id), tags_by_trade.get(t.id, []), s,
                                              attachments=files.get(("trade", t.id), []), timeframe=timeframes.get(t.deployment_id or -1))
                        for t in data["trades"]],
            "manual_entries": [entries.manual_payload(m, s, attachments=files.get(("manual", m.id), [])) for m in manual],
            "score": data["score"],
            # M76 MP-5: per check-card type he pressed Place with this week, the trades and how they ended (numbers only)
            "accepted_warnings": service.accepted_of(service.review_trades(data["trades"]), data["entries"])}


REVIEW_QUESTION = ("Explain this weekly trading review in plain language: what the numbers show about the week and which "
                   "behaviours the losses came with. Describe only; do not advise any trade, security or action.")


@router.get("/review")
async def weekly_review(http_request: Request, week: str | None = Query(default=None, pattern=WEEK_PATTERN), history: int = Query(default=4, ge=0, le=12),
                        narrate: bool = Query(default=False, description="ask the organisation's AI provider to explain the numbers (checked)"),
                        user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Z6-b: the weekly review - every number from the trader's own journal (totals, setups, behaviour costs, the
    discipline score, the trader's own previous weeks), with plain-language lines that describe them. `narrate=true`
    asks the Copilot to explain the same facts: its text must use only those numbers and pass the advice filter, else
    the lines stay the explanation. Never a leaderboard: only this trader's weeks."""
    await _flag(session, user)
    review = await service.weekly_review(session, user, _week_or_422(week), history_weeks=history)
    if review["totals"]["trades"]:
        from app.growth import activation  # AUD-G2.4: the week's rows are committed by the review itself
        await activation.record_step(session, user, "first_journal_review")
    explanation: dict[str, Any] = {"source": "rules", "text": "\n".join(review["lines"])}
    if narrate and review["totals"]["trades"]:
        from app.ai.rate_limit import ai_rate_limit
        try:
            await ai_rate_limit(http_request, user, session)    # A4: an AI call counts toward the plan's AI limit
        except HTTPException as exc:
            if exc.status_code != 429:
                raise
            explanation["note"] = "AI explanation not used (the AI limit for this minute is used up); the numbers are explained from the rules"
        else:
            explanation.update(await _narrate(session, user, review["lines"]))
    review["explanation"] = explanation
    return review


async def _narrate(session: AsyncSession, user: User, facts: list[str]) -> dict[str, Any]:
    from app.ai import copilot, metering
    from app.ai.compliance_terms import KIND_COPILOT, latest
    from app.db.models import Tenant
    if await latest(session, KIND_COPILOT, tenant_id=user.tenant_id, user_id=user.id) is None:
        return {"note": "AI explanation needs the Copilot acknowledgement (AI Copilot page); the numbers are explained from the rules"}
    from app.platform.controls import flag_enabled
    if not await flag_enabled(session, "ai_copilot", user.tenant_id):
        return {"note": "The AI Copilot is turned off; the numbers are explained from the rules"}
    tenant = await session.get(Tenant, user.tenant_id)
    if tenant is None:
        return {"note": "No organisation record; the numbers are explained from the rules"}
    from app.ai import resolve as ai_resolve
    provider = await ai_resolve.provider_for_user(session, user, tenant, "knowledge")
    if provider.name == "rule_based":
        reason = getattr(provider, "reason", "") or "no AI provider configured"
        return {"note": f"AI not used ({reason}); the numbers are explained from the rules"}
    text, why = await copilot.narrate(provider, "en", "weekly review of the trader's own journal", REVIEW_QUESTION, facts)
    if text:
        # Stricter than the Copilot's own filter: a review only describes a finished week. A "framed" reply (a specific
        # call kept with a disclaimer elsewhere) or any instruction / forward-looking / buy-sell wording is not shown.
        advice = review_advice_in(text)
        if why == "framed" or advice:
            text, why = None, "it gave advice: " + (", ".join(f'"{a}"' for a in advice[:3]) if advice else "a specific trade call")
    await ai_resolve.mark_used(session, user.tenant_id, provider, error=None if text else f"weekly review explanation not used ({why})")
    await session.commit()
    if not text:
        return {"note": f"AI explanation not used ({why}); the numbers are explained from the rules", "usage": metering.spent_by(provider)}
    return {"source": "ai", "text": text, "usage": metering.spent_by(provider)}


@router.get("/trades/{trade_id}")
async def journal_trade(trade_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await _flag(session, user)
    trade = await service.own_trade(session, user, trade_id)
    if trade is None:
        raise HTTPException(status_code=404, detail="No such trade")
    s = await journal_settings.load(session, user)
    payload = await entries.trade_entry(session, user, trade, s)      # created from the trade row when missing (committed)
    from app.growth import activation  # AUD-G2.4
    await activation.record_step(session, user, "first_journal_review")
    return payload


class TagBody(BaseModel):
    tag: str = Field(min_length=2, max_length=30)
    note: str | None = Field(default=None, max_length=300)


@router.post("/trades/{trade_id}/tags", status_code=201)
async def add_tag(trade_id: int, body: TagBody, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """The trader tags a trade by hand (a behaviour the detectors cannot see). Stored as CONFIRMED."""
    await _flag(session, user)
    trade = await service.own_trade(session, user, trade_id)
    if trade is None:
        raise HTTPException(status_code=404, detail="No such trade")
    try:
        row = await service.add_user_tag(session, user, trade, body.tag.strip().lower(), body.note)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return service.tag_dict(row)


class TagDecision(BaseModel):
    status: str = Field(pattern=r"^(CONFIRMED|DISMISSED|SUGGESTED)$")


@router.patch("/tags/{tag_id}")
async def decide_tag(tag_id: int, body: TagDecision, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Confirm or dismiss a tag (SUGGESTED puts it back to undecided). A dismissed tag never counts in the score."""
    await _flag(session, user)
    row = await service.set_tag_status(session, user, tag_id, body.status)
    if row is None:
        raise HTTPException(status_code=404, detail="No such tag")
    return service.tag_dict(row)


# --- M62 JN-2: the trader's own layer of an entry (an AiAlgoDesk trade or a manual one) ---------------------------------------
# Every route below reads and writes only the logged-in trader's own entries: another user's or another organisation's
# answers 404. None of them places, changes or blocks an order; a manual trade is journal data only.

UPLOAD_CHUNK = 64 * 1024


def _http(exc: entries.EntryError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


async def _ref(session: AsyncSession, user: User, kind: str, ref_id: int) -> entries.Ref:
    await _flag(session, user)
    ref = await entries.own_ref(session, user, kind, ref_id)
    if ref is None:
        raise HTTPException(status_code=404, detail="No such trade" if kind == "trade" else "No such manual trade")
    return ref


class NotesBody(BaseModel):
    notes: str | None = Field(default=None, max_length=20000)


class UserTagsBody(BaseModel):
    tags: list[str] = Field(default_factory=list, max_length=30)


class ChecklistItem(BaseModel):
    rule: str = Field(min_length=1, max_length=200)
    followed: bool | None = None


class ChecklistBody(BaseModel):
    items: list[ChecklistItem] = Field(min_length=1, max_length=40)


async def _notes(kind: str, ref_id: int, body: NotesBody, user: User, session: AsyncSession) -> dict[str, Any]:
    ref = await _ref(session, user, kind, ref_id)
    return {"kind": ref.kind, "id": ref.id, "notes": await entries.set_notes(session, user, ref, body.notes)}


async def _user_tags(kind: str, ref_id: int, body: UserTagsBody, user: User, session: AsyncSession) -> dict[str, Any]:
    ref = await _ref(session, user, kind, ref_id)
    s = await journal_settings.load(session, user)
    try:
        tags = await entries.set_user_tags(session, user, ref, body.tags, s)
    except entries.EntryError as exc:
        raise _http(exc) from exc
    return {"kind": ref.kind, "id": ref.id, "user_tags": tags, "custom_tags": list(s.custom_tags)}


async def _checklist(kind: str, ref_id: int, body: ChecklistBody, user: User, session: AsyncSession) -> dict[str, Any]:
    ref = await _ref(session, user, kind, ref_id)
    s = await journal_settings.load(session, user)
    try:
        items = await entries.set_checklist(session, user, ref, [i.model_dump() for i in body.items], s)
    except entries.EntryError as exc:
        raise _http(exc) from exc
    return {"kind": ref.kind, "id": ref.id, "checklist": items}


async def _read_upload(file: UploadFile, limit: int) -> bytes:
    """At most the size limit plus one byte is read, so an oversize upload is refused without holding all of it."""
    data = bytearray()
    while True:
        chunk = await file.read(UPLOAD_CHUNK)
        if not chunk:
            break
        data.extend(chunk)
        if len(data) > limit:
            raise HTTPException(status_code=413, detail=f"The image is larger than {limit / (1024 * 1024):g} MB (your journal limit). "
                                                        "Crop it or save it smaller, then try again.")
    return bytes(data)


async def _attach(kind: str, ref_id: int, file: UploadFile | None, user: User, session: AsyncSession) -> dict[str, Any]:
    ref = await _ref(session, user, kind, ref_id)        # whose entry first: another organisation gets 404, never a 422
    if file is None:
        raise HTTPException(status_code=422, detail="Choose an image (PNG or JPEG) to attach.")
    s = await journal_settings.load(session, user)
    data = await _read_upload(file, entries.size_limit_bytes(s))
    try:
        row = await entries.add_attachment(session, user, ref, data, s)
    except entries.EntryError as exc:
        raise _http(exc) from exc
    return entries.attachment_dict(row)


async def _chart(kind: str, ref_id: int, at: str, user: User, session: AsyncSession) -> Response:
    from app.journal import snapshots
    ref = await _ref(session, user, kind, ref_id)
    try:
        # P2-8 J1-2: an AiAlgoDesk trade's picture is stored on its first draw and read from the store after that
        png = await (snapshots.picture(session, user, ref.trade, at) if ref.trade is not None else entries.chart_png(session, user, ref, at))
    except entries.EntryError as exc:
        raise _http(exc) from exc
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "private, max-age=300"})


@router.patch("/trades/{trade_id}/notes")
async def trade_notes(trade_id: int, body: NotesBody, user: User = Depends(get_current_user),
                      session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """The trader's notes on an AiAlgoDesk trade (empty text clears them); editable any time, open or closed."""
    return await _notes("trade", trade_id, body, user, session)


@router.patch("/manual/{manual_id}/notes")
async def manual_notes(manual_id: int, body: NotesBody, user: User = Depends(get_current_user),
                       session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await _notes("manual", manual_id, body, user, session)


@router.patch("/trades/{trade_id}/user-tags")
async def trade_user_tags(trade_id: int, body: UserTagsBody, user: User = Depends(get_current_user),
                          session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Replaces the trade's own mistake / emotion tags, from the trader's own tag list (journal settings)."""
    return await _user_tags("trade", trade_id, body, user, session)


@router.patch("/manual/{manual_id}/user-tags")
async def manual_user_tags(manual_id: int, body: UserTagsBody, user: User = Depends(get_current_user),
                           session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await _user_tags("manual", manual_id, body, user, session)


@router.patch("/trades/{trade_id}/checklist")
async def trade_checklist(trade_id: int, body: ChecklistBody, user: User = Depends(get_current_user),
                          session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Answers rules of the trader's own checklist (yes / no; null clears an answer)."""
    return await _checklist("trade", trade_id, body, user, session)


@router.patch("/manual/{manual_id}/checklist")
async def manual_checklist(manual_id: int, body: ChecklistBody, user: User = Depends(get_current_user),
                           session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await _checklist("manual", manual_id, body, user, session)


@router.post("/trades/{trade_id}/attachments", status_code=201)
async def trade_attachment(trade_id: int, file: UploadFile | None = File(default=None), user: User = Depends(get_current_user),
                           session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Attaches one PNG or JPEG image (re-encoded, metadata removed, stored privately for this organisation); at most
    the trader's own size limit (journal settings, default 5 MB)."""
    return await _attach("trade", trade_id, file, user, session)


@router.post("/manual/{manual_id}/attachments", status_code=201)
async def manual_attachment(manual_id: int, file: UploadFile | None = File(default=None), user: User = Depends(get_current_user),
                            session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await _attach("manual", manual_id, file, user, session)


@router.get("/attachments/{attachment_id}")
async def get_attachment(attachment_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> Response:
    await _flag(session, user)
    row = await entries.own_attachment(session, user, attachment_id)
    data = entries.read_attachment(row) if row is not None else None
    if data is None:
        raise HTTPException(status_code=404, detail="No such image")
    return Response(content=data, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@router.delete("/attachments/{attachment_id}")
async def delete_attachment(attachment_id: int, user: User = Depends(get_current_user),
                            session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await _flag(session, user)
    row = await entries.own_attachment(session, user, attachment_id)
    if row is None:
        raise HTTPException(status_code=404, detail="No such image")
    await entries.delete_attachment(session, row)
    return {"deleted": attachment_id}


@router.get("/trades/{trade_id}/chart")
async def trade_chart(trade_id: int, at: str = Query(default="entry", pattern=r"^(entry|exit)$"), user: User = Depends(get_current_user),
                      session: AsyncSession = Depends(get_session)) -> Response:
    """The chart snapshot at entry or exit, drawn on the server from the stored candles up to that instant, with the
    entry, exit and stop marked (PNG; nothing stored)."""
    return await _chart("trade", trade_id, at, user, session)


@router.get("/manual/{manual_id}/chart")
async def manual_chart(manual_id: int, at: str = Query(default="entry", pattern=r"^(entry|exit)$"), user: User = Depends(get_current_user),
                       session: AsyncSession = Depends(get_session)) -> Response:
    return await _chart("manual", manual_id, at, user, session)


class ManualTradeBody(BaseModel):
    """A trade done outside AiAlgoDesk, as the trader records it. Only symbol, direction, quantity, entry time and entry price
    are required; every other value is his own and stays empty when he leaves it out."""
    symbol: str = Field(min_length=1, max_length=50)
    exchange: str | None = Field(default=None, max_length=20)
    instrument_kind: str | None = Field(default=None, max_length=12)
    direction: str = Field(pattern=r"^(LONG|SHORT|long|short)$")
    quantity: float
    entry_time: datetime
    entry_price: float
    stop_loss: float | None = None
    target: float | None = None
    exit_time: datetime | None = None
    exit_price: float | None = None
    exit_reason: str | None = Field(default=None, max_length=100)
    charges: float | None = None
    setup: str | None = Field(default=None, max_length=100)
    timeframe: str | None = Field(default=None, max_length=10)
    area: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=20000)


@router.post("/manual", status_code=201)
async def add_manual_trade(body: ManualTradeBody, user: User = Depends(get_current_user),
                           session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Records a trade done OUTSIDE AiAlgoDesk in the trader's journal, marked as manual. Journal data only: it never creates
    an order or a position, never calls a broker and never enters the P&L books, risk counters or discipline score."""
    await _flag(session, user)
    try:
        row = await entries.add_manual(session, user, body.model_dump())
    except entries.EntryError as exc:
        raise _http(exc) from exc
    return await entries.manual_entry(session, user, row, await journal_settings.load(session, user))


@router.get("/manual")
async def list_manual_trades(limit: int = Query(default=100, ge=1, le=500), user: User = Depends(get_current_user),
                             session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """The trader's manual (outside-AiAlgoDesk) trades, newest first."""
    await _flag(session, user)
    s = await journal_settings.load(session, user)
    rows = await entries.list_manual(session, user, limit=limit)
    files = await entries.attachments_of(session, user, [entries.Ref(manual=r) for r in rows])
    return {"entries": [entries.manual_payload(r, s, attachments=files.get(("manual", r.id), [])) for r in rows]}


@router.get("/manual/{manual_id}")
async def get_manual_trade(manual_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    ref = await _ref(session, user, "manual", manual_id)
    assert ref.manual is not None
    return await entries.manual_entry(session, user, ref.manual, await journal_settings.load(session, user))


@router.delete("/manual/{manual_id}")
async def delete_manual_trade(manual_id: int, user: User = Depends(get_current_user),
                              session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Removes a manual entry the trader added (with its images). AiAlgoDesk trades cannot be removed from the journal."""
    ref = await _ref(session, user, "manual", manual_id)
    assert ref.manual is not None
    await entries.delete_manual(session, user, ref.manual)
    return {"deleted": manual_id}


# --- M88: import outside-AiAlgoDesk trades from a file, and each one on its own chart -------------------------------------------

import_rate_limit = user_rate_limit("journal_import", limit=30, window_seconds=60)
trade_chart_rate_limit = user_rate_limit("journal_trade_chart", limit=60, window_seconds=60)


async def _import_file(file: UploadFile | None, mapping: str | None) -> tuple[str, bytes, dict[str, Any] | None]:
    """The upload (at most the import limit plus one byte is read) and the column mapping he chose (JSON), if any."""
    import json
    if file is None:
        raise HTTPException(status_code=422, detail="Choose a .csv, .xlsx or .xls file.")
    data = bytearray()
    while True:
        chunk = await file.read(UPLOAD_CHUNK)
        if not chunk:
            break
        data.extend(chunk)
        if len(data) > importer.IMPORT_MAX_BYTES:
            raise HTTPException(status_code=413, detail=f"The file is larger than {importer.IMPORT_MAX_BYTES // (1024 * 1024)} MB. "
                                                        "Split it into smaller files.")
    chosen: dict[str, Any] | None = None
    if mapping:
        try:
            chosen = json.loads(mapping)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="The column choices could not be read. Choose them again.") from exc
        if not isinstance(chosen, dict):
            raise HTTPException(status_code=422, detail="The column choices could not be read. Choose them again.")
    return file.filename or "file", bytes(data), chosen


@router.post("/import/preview", dependencies=[Depends(import_rate_limit)])
async def import_preview(file: UploadFile | None = File(default=None), mapping: str | None = Form(default=None, max_length=5000),
                         user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """M88: what importing this file would add to the trader's journal - the rows read, the rows with a problem and why,
    the round-trip trades and the ones already in his journal. Nothing is stored."""
    await _flag(session, user)
    name, data, chosen = await _import_file(file, mapping)
    try:
        return await importer.preview(session, user, name, data, chosen)
    except importer.ImportFileError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@router.post("/import", dependencies=[Depends(import_rate_limit)])
async def import_commit(file: UploadFile | None = File(default=None), mapping: str | None = Form(default=None, max_length=5000),
                        user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """M88: stores the file's new trades as his own manual (outside-AiAlgoDesk) journal entries; duplicates are skipped.
    Journal data only: no order, position, broker call, P&L book or risk counter is touched."""
    await _flag(session, user)
    name, data, chosen = await _import_file(file, mapping)
    try:
        return await importer.commit(session, user, name, data, chosen)
    except importer.ImportFileError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@router.get("/manual/{manual_id}/trade-chart", dependencies=[Depends(trade_chart_rate_limit)])
async def manual_trade_chart(manual_id: int, tf: str = Query(default="15m", pattern="^(5m|15m|1h|1d)$"),
                             user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """M88: the candles around his outside trade with its entry and exit marked. Owner 19 Nov: 15 minutes by default,
    his choice of 5m / 1h / Daily - intraday from his own broker's history only, Daily from the end-of-day files."""
    ref = await _ref(session, user, "manual", manual_id)
    assert ref.manual is not None
    return await trade_chart_view.chart(session, ref.manual, user=user, tf=tf)


@router.get("/manual/{manual_id}/trade-chart.png", dependencies=[Depends(trade_chart_rate_limit)])
async def manual_trade_chart_png(manual_id: int, cvd: bool = False, tf: str = Query(default="15m", pattern="^(5m|15m|1h|1d)$"),
                                 user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> Response:
    """M88: "Save image" of that chart (the study renderer's pixels)."""
    ref = await _ref(session, user, "manual", manual_id)
    assert ref.manual is not None
    data = await trade_chart_view.png(session, ref.manual, user=user, tf=tf, cvd=cvd)
    name = f"{ref.manual.symbol.replace(' ', '-')}-trade-{ref.manual.id}.png"
    return Response(content=data, media_type="image/png", headers={"Content-Disposition": f'attachment; filename="{name}"'})


# --- P2-8 J1-1: trades placed in his own broker app -------------------------------------------------------------------

broker_sync_rate_limit = user_rate_limit("journal_broker_sync", limit=6, window_seconds=60)


@router.post("/broker-sync", dependencies=[Depends(broker_sync_rate_limit)])
async def broker_sync_now(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Reads today's trade book of each of his own signed-in broker sessions (read-only) and journals the trades done
    outside AiAlgoDesk; fills of orders AiAlgoDesk placed are matched to those trades, and nothing is journalled twice."""
    await _flag(session, user)
    from app.journal import broker_sync
    return await broker_sync.sync_user(session, user)


# --- P2-8 J2: the 20-second check-in (his own answers; private: only his own routes read them) ------------------------

class CheckinBody(BaseModel):
    """Every field optional; a field left out is not touched, null clears it."""
    model_config = {"extra": "forbid"}
    feeling_before: str | None = None
    confidence: int | None = None
    feeling_after: str | None = None
    plan_followed: str | None = None
    mistake: str | None = None
    lesson: str | None = Field(default=None, max_length=1000)
    setup_name: str | None = Field(default=None, max_length=300)


class CheckinNote(BaseModel):
    text: str = Field(max_length=1000)


class CheckinDismiss(BaseModel):
    moment: str = Field(pattern=r"^(open|close)$")


async def _checkin_view(session: AsyncSession, user: User, ref: entries.Ref) -> dict[str, Any]:
    from app.journal import checkin
    s = await journal_settings.load(session, user)
    default_setup = ref.trade.strategy_id if ref.trade is not None else (ref.manual.setup if ref.manual is not None else None)
    return checkin.view(await checkin.load(session, user, ref), s, default_setup=default_setup)


async def _checkin_get(kind: str, ref_id: int, user: User, session: AsyncSession) -> dict[str, Any]:
    return await _checkin_view(session, user, await _ref(session, user, kind, ref_id))


async def _checkin_put(kind: str, ref_id: int, body: CheckinBody, user: User, session: AsyncSession) -> dict[str, Any]:
    from app.journal import checkin
    ref = await _ref(session, user, kind, ref_id)
    s = await journal_settings.load(session, user)
    try:
        await checkin.save(session, user, ref, body.model_dump(exclude_unset=True), s)
    except entries.EntryError as exc:
        raise _http(exc) from exc
    return await _checkin_view(session, user, ref)


async def _checkin_note(kind: str, ref_id: int, body: CheckinNote, user: User, session: AsyncSession) -> dict[str, Any]:
    from app.journal import checkin
    ref = await _ref(session, user, kind, ref_id)
    try:
        await checkin.add_note(session, user, ref, body.text)
    except entries.EntryError as exc:
        raise _http(exc) from exc
    return await _checkin_view(session, user, ref)


async def _checkin_dismiss(kind: str, ref_id: int, body: CheckinDismiss, user: User, session: AsyncSession) -> dict[str, Any]:
    from app.journal import checkin
    ref = await _ref(session, user, kind, ref_id)
    await checkin.dismiss(session, user, ref, body.moment)
    return {"dismissed": body.moment}


@router.get("/trades/{trade_id}/checkin")
async def trade_checkin(trade_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await _checkin_get("trade", trade_id, user, session)


@router.put("/trades/{trade_id}/checkin")
async def save_trade_checkin(trade_id: int, body: CheckinBody, user: User = Depends(get_current_user),
                             session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await _checkin_put("trade", trade_id, body, user, session)


@router.post("/trades/{trade_id}/checkin/notes", status_code=201)
async def trade_checkin_note(trade_id: int, body: CheckinNote, user: User = Depends(get_current_user),
                             session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await _checkin_note("trade", trade_id, body, user, session)


@router.post("/trades/{trade_id}/checkin/dismiss")
async def trade_checkin_dismiss(trade_id: int, body: CheckinDismiss, user: User = Depends(get_current_user),
                                session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await _checkin_dismiss("trade", trade_id, body, user, session)


@router.get("/manual/{manual_id}/checkin")
async def manual_checkin(manual_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await _checkin_get("manual", manual_id, user, session)


@router.put("/manual/{manual_id}/checkin")
async def save_manual_checkin(manual_id: int, body: CheckinBody, user: User = Depends(get_current_user),
                              session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await _checkin_put("manual", manual_id, body, user, session)


@router.post("/manual/{manual_id}/checkin/notes", status_code=201)
async def manual_checkin_note(manual_id: int, body: CheckinNote, user: User = Depends(get_current_user),
                              session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await _checkin_note("manual", manual_id, body, user, session)


@router.post("/manual/{manual_id}/checkin/dismiss")
async def manual_checkin_dismiss(manual_id: int, body: CheckinDismiss, user: User = Depends(get_current_user),
                                 session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await _checkin_dismiss("manual", manual_id, body, user, session)


@router.get("/checkins/waiting")
async def checkins_waiting(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """His entries opened / closed in the last days whose check-in half is not answered (or put off with "Not now")."""
    await _flag(session, user)
    from app.journal import checkin
    return {"waiting": await checkin.waiting(session, user)}


# --- P2-8 J3: daily / weekly / monthly reviews (his own trades; the first-20 rule) -----------------------------------

MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"


@router.get("/daily")
async def daily_review(day: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"), user: User = Depends(get_current_user),
                       session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """One day's card (IST day; default today): trades, result, plan followed, feelings, confirmed tags, one fact
    done well."""
    await _flag(session, user)
    from app.journal import review_data, reviews
    from app.market_data.calendar import IST
    try:
        the_day = datetime.fromisoformat(day).date() if day else datetime.now(IST).date()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="day must be a date (YYYY-MM-DD)") from exc
    s = await journal_settings.load(session, user)
    start, end = review_data.day_bounds(the_day)
    units = await review_data.units(session, user, start, end)
    return reviews.daily_card(the_day.isoformat(), units, await review_data.gate(session, user, s), s.feelings)


@router.get("/review/extras")
async def weekly_extras(week: str | None = Query(default=None, pattern=WEEK_PATTERN), user: User = Depends(get_current_user),
                        session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """The weekly review's additions: plan followed, feeling / confidence vs result, the most frequent mistake, the
    biggest moves, the notable trades and his answer to the week's question."""
    await _flag(session, user)
    from app.journal import review_data, reviews
    label, start, end = service.week_bounds(_week_or_422(week))
    s = await journal_settings.load(session, user)
    units = await review_data.units(session, user, start, end)
    return reviews.weekly_extras(label, units, await review_data.gate(session, user, s), s.feelings,
                                 await review_data.answer_of(session, user, label))


@router.get("/monthly")
async def monthly_review(month: str | None = Query(default=None, pattern=MONTH_PATTERN), user: User = Depends(get_current_user),
                         session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """The month: the discipline score and plan followed week by week, best / worst setup by his own numbers, totals."""
    await _flag(session, user)
    from app.journal import review_data, reviews
    from app.market_data.calendar import IST
    label = month or datetime.now(IST).strftime("%Y-%m")
    start, end = review_data.month_bounds(label)
    s = await journal_settings.load(session, user)
    units = await review_data.units(session, user, start, end)
    g = await review_data.gate(session, user, s)
    weeks = []
    for week in review_data.month_weeks(label):
        data = await service.refresh_week(session, user, week)
        w_units = await review_data.units(session, user, data["start"], data["end"])
        weeks.append({"week": week, "score": data["score"]["score"], "plan": reviews.plan_counts(w_units, g.needed),
                      "trades": len(w_units)})
    return reviews.monthly(label, units, g, weeks, await review_data.answer_of(session, user, label))


class ReflectionBody(BaseModel):
    period: str = Field(pattern=r"^\d{4}-(W\d{2}|0[1-9]|1[0-2])$")
    answer: str = Field(max_length=1000)


@router.put("/reflection")
async def save_reflection(body: ReflectionBody, user: User = Depends(get_current_user),
                          session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """His answer to a week's / month's reflection question (his own words; empty removes it)."""
    await _flag(session, user)
    from app.journal import review_data
    return {"period": body.period, "answer": await review_data.save_answer(session, user, body.period, body.answer)}


# --- P2-8 J4: My proof -------------------------------------------------------------------------------------------------

class OwnProofBody(BaseModel):
    text: str = Field(max_length=1000)
    happened_on: str | None = Field(default=None, max_length=10)


class PinBody(BaseModel):
    key: str = Field(max_length=80)
    pinned: bool


@router.get("/proof")
async def my_proof(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Facts of good process from his own trades (last 90 days) and his own entries, pinned first. Facts only."""
    await _flag(session, user)
    from app.journal import plans
    return await plans.proof_page(session, user)


@router.post("/proof", status_code=201)
async def add_my_proof(body: OwnProofBody, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await _flag(session, user)
    from app.journal import plans
    try:
        row = await plans.add_own_proof(session, user, body.text, body.happened_on)
    except entries.EntryError as exc:
        raise _http(exc) from exc
    return {"id": row.id, "key": row.fact_key}


@router.put("/proof/pin")
async def pin_my_proof(body: PinBody, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await _flag(session, user)
    from app.journal import plans
    try:
        await plans.pin(session, user, body.key, body.pinned)
    except entries.EntryError as exc:
        raise _http(exc) from exc
    return {"key": body.key, "pinned": body.pinned}


@router.delete("/proof/{proof_id}")
async def remove_my_proof(proof_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await _flag(session, user)
    from app.journal import plans
    if not await plans.remove_own_proof(session, user, proof_id):
        raise HTTPException(status_code=404, detail="No such entry")
    return {"deleted": proof_id}


# --- P2-8 J5: if-then plans and process goals (his own words) ----------------------------------------------------------

class PlanBody(BaseModel):
    model_config = {"extra": "forbid"}
    kind: str = Field(max_length=10)
    if_text: str | None = Field(default=None, max_length=1000)
    then_text: str | None = Field(default=None, max_length=1000)
    trigger: str | None = Field(default=None, max_length=10)
    metric: str | None = Field(default=None, max_length=20)
    target_pct: int | None = None
    period: str | None = Field(default=None, max_length=5)


class PlanPatch(BaseModel):
    model_config = {"extra": "forbid"}
    if_text: str | None = Field(default=None, max_length=1000)
    then_text: str | None = Field(default=None, max_length=1000)
    trigger: str | None = Field(default=None, max_length=10)
    metric: str | None = Field(default=None, max_length=20)
    target_pct: int | None = None
    period: str | None = Field(default=None, max_length=5)
    active: bool | None = None


@router.get("/plans")
async def my_plans(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """His if-then plans and process goals, with each active goal's progress (counts; a share only on enough trades)."""
    await _flag(session, user)
    from app.journal import plans
    s = await journal_settings.load(session, user)
    return {"plans": [plans.plan_dict(r) for r in await plans.plans_of(session, user)],
            "goals": await plans.goals_progress(session, user, s)}


@router.post("/plans", status_code=201)
async def add_my_plan(body: PlanBody, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await _flag(session, user)
    from app.journal import plans
    try:
        row = await plans.add_plan(session, user, body.model_dump())
    except entries.EntryError as exc:
        raise _http(exc) from exc
    return plans.plan_dict(row)


@router.patch("/plans/{plan_id}")
async def change_my_plan(plan_id: int, body: PlanPatch, user: User = Depends(get_current_user),
                         session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await _flag(session, user)
    from app.journal import plans
    row = await plans.own_plan(session, user, plan_id)
    if row is None:
        raise HTTPException(status_code=404, detail="No such plan")
    try:
        row = await plans.update_plan(session, row, body.model_dump(exclude_unset=True))
    except entries.EntryError as exc:
        raise _http(exc) from exc
    return plans.plan_dict(row)


@router.delete("/plans/{plan_id}")
async def remove_my_plan(plan_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await _flag(session, user)
    from app.journal import plans
    row = await plans.own_plan(session, user, plan_id)
    if row is None:
        raise HTTPException(status_code=404, detail="No such plan")
    await session.delete(row)
    await session.commit()
    return {"deleted": plan_id}


@router.get("/today")
async def journal_today(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """The Journal's Today tab: his if-then plans, the ones a recent stop hit / loss brings back, his goals, his last
    good decision and, after a loss, how often he followed his plan in his last trades."""
    await _flag(session, user)
    from app.journal import plans
    s = await journal_settings.load(session, user)
    return await plans.today(session, user, s)
