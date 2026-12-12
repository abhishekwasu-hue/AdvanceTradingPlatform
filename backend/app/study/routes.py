"""M77 SX-2: the saved study routes (`ui_v2` + `study_export`; 404 while either is off). Read-only data: nothing here
places, changes or blocks an order.

* `POST   /api/studies`            - save a study from REFERENCES only (instrument key, timeframes, visible ranges, ticked
                                     sections, his title, notes and checklist answers; SX-6: his open trade plan's
                                     contracts / sides / lots / planned prices / exits and the signed check cards); the
                                     server reads and computes every number itself (app/study/snapshot.py,
                                     plan_sections.py). Over the size bound: 413 with a plain sentence.
* `GET    /api/studies`            - My studies: his own, newest first; search by symbol and IST date range.
* `GET    /api/studies/{id}`       - one of his studies with its snapshot.
* `GET    /api/studies/{id}/json`  - the snapshot as a JSON file (same study = same bytes).
* `GET    /api/studies/{id}/pdf`   - the study as an A4 PDF (SX-3), rebuilt from the snapshot (same study = same bytes).
* `GET    /api/studies/{id}/png`   - SX-4: the charts as one phone-friendly column PNG; `?tf=15m`: one chart only
                                     ("Save as image"). Rebuilt from the snapshot (same study = same bytes).
* `GET    /api/studies/{id}/csv`   - SX-5: every table of the study as CSV files in one ZIP; `?table=areas`: that table
                                     as one CSV (plain numbers). Same study = same bytes.
* `DELETE /api/studies/{id}`       - deletes one of his studies.
Self-scoped: the caller's own rows inside his organisation; another member's study is "not found".
"""
from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.log import write_audit_log
from app.auth.dependencies import get_current_user
from app.charts import price_action_layer as pal
from app.charts import read_chart as R
from app.core import config
from app.core.rate_limit import user_rate_limit
from app.db.models import User
from app.db.session import get_session
from app.study import sections, store
from app.study import snapshot as S
from app.study.csv_export import NoSuchTable, table_csv, zip_all
from app.study.numfmt import format_number
from app.study.pdf import PdfTooLarge, study_pdf
from app.study.png import NoSuchChart, PngTooLarge, chart_png, study_png

FLAG = "study_export"
router = APIRouter(prefix="/api/studies", tags=["studies"])
pdf_rate_limited = user_rate_limit("study_pdf", config.STUDY_PDF_PER_MINUTE, 60.0,
                                   "You downloaded several study PDFs just now - wait a minute, then try again.")
png_rate_limited = user_rate_limit("study_png", config.STUDY_PDF_PER_MINUTE, 60.0,
                                   "You downloaded several study pictures just now - wait a minute, then try again.")
rate_limited = user_rate_limit("study_save", config.STUDY_SAVES_PER_MINUTE, 60.0,
                               "You saved several studies just now - wait a minute, then save again.")
Timeframe = Literal["1m", "3m", "5m", "15m", "30m", "1h", "1d"]
Section = Literal["cover", "charts", "structure", "areas", "ai_card", "option_context", "trade_plan", "pre_trade_check",
                  "scenarios", "similar_setups", "results", "news", "notes"]


def _aware(v: datetime | None) -> datetime | None:
    if v is None:
        return None
    return v.astimezone(UTC) if v.tzinfo else v.replace(tzinfo=UTC)


class VisibleRange(BaseModel):
    model_config = ConfigDict(extra="ignore")
    start: datetime | None = None
    end: datetime | None = None

    @field_validator("start", "end")
    @classmethod
    def _utc(cls, v: datetime | None) -> datetime | None:
        return _aware(v)


class PlanLeg(BaseModel):
    """One leg of his open plan: the contract, his side and lots and the price he plans it at (his own input, as typed on
    the plan panel). The lot size, the payoff and every other number are the server's."""
    model_config = ConfigDict(extra="ignore")
    expiry: date
    strike: float | None = Field(default=None, gt=0, lt=10_000_000, allow_inf_nan=False)
    right: Literal["CE", "PE", "FUT"]
    side: Literal["BUY", "SELL"]
    lots: int = Field(ge=1, le=1000)
    price: float | None = Field(default=None, gt=0, lt=10_000_000, allow_inf_nan=False)


class PlanEquity(BaseModel):
    model_config = ConfigDict(extra="ignore")
    side: Literal["BUY", "SELL"] | None = None
    quantity: int | None = Field(default=None, ge=1, le=10_000_000)
    price: float | None = Field(default=None, gt=0, lt=10_000_000, allow_inf_nan=False)


class PlanExits(BaseModel):
    """The exits he set at entry, as he set them (each Not set until he fills it in)."""
    model_config = ConfigDict(extra="ignore")
    stop_kind: Literal["POINTS", "PCT", "RUPEES"] | None = None
    stop: float | None = Field(default=None, gt=0, lt=10_000_000, allow_inf_nan=False)
    target_kind: Literal["POINTS", "PCT", "RUPEES"] | None = None
    target: float | None = Field(default=None, gt=0, lt=10_000_000, allow_inf_nan=False)
    trail_kind: Literal["POINTS", "PCT", "ATR"] | None = None
    trail: float | None = Field(default=None, gt=0, lt=10_000_000, allow_inf_nan=False)
    time_minutes: int | None = Field(default=None, ge=1, le=100_000)
    time_at: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    combined: Literal["MTM_INR", "NET_PREMIUM", "SPOT"] | None = None


class PlanRef(BaseModel):
    """SX-6 (M77Q-5): the plan he has open beside the chart - references and his own inputs only."""
    model_config = ConfigDict(extra="ignore")
    kind: Literal["OPTIONS", "FUTURE", "EQUITY"]
    legs: list[PlanLeg] = Field(default_factory=list, max_length=12)
    equity: PlanEquity | None = None
    exits: PlanExits | None = None


class CheckCard(BaseModel):
    """SX-6 (M77Q-6): one check card answer exactly as the server returned it, with its signature (verified on save)."""
    model_config = ConfigDict(extra="ignore")
    instrument: str = Field(min_length=1, max_length=80)
    findings: list[dict[str, Any]] = Field(default_factory=list, max_length=40)
    checked_at: str = Field(min_length=1, max_length=40)
    signature: str = Field(min_length=1, max_length=128)


class CreateBody(BaseModel):
    """References and his own inputs only. Unknown fields (an area, a result, a computed number) are dropped, never read."""
    model_config = ConfigDict(extra="ignore")
    instrument: str = Field(min_length=1, max_length=100)
    timeframes: list[Timeframe] = Field(min_length=1, max_length=S.MAX_TIMEFRAMES)
    sections: list[Section] | None = None                 # None = every section (PD-1: all on by default)
    title: str | None = Field(default=None, max_length=120)
    notes: str | None = None                              # his own words, kept verbatim (bound checked with a plain message)
    checklist: list[bool | None] | None = Field(default=None, max_length=20)
    visible: dict[Timeframe, VisibleRange] | None = None
    plan: PlanRef | None = None                           # SX-6: None = no trade plan was open
    check_cards: list[CheckCard] | None = Field(default=None, max_length=24)


async def _flags(session: AsyncSession, user: User) -> None:
    from app.platform.controls import flag_enabled
    for name in ("ui_v2", FLAG):
        if not await flag_enabled(session, name, user.tenant_id):
            raise HTTPException(status_code=404, detail="Not found", headers={"X-Feature-Disabled": name})


def _check_inputs(body: CreateBody) -> None:
    if len(set(body.timeframes)) != len(body.timeframes):
        raise HTTPException(status_code=422, detail="Choose each timeframe once.")
    if body.notes is not None and len(body.notes) > config.STUDY_NOTES_MAX_CHARS:
        raise HTTPException(status_code=422, detail=f"Your notes are longer than {format_number(config.STUDY_NOTES_MAX_CHARS)} "
                                                    "characters. Shorten them, then save again.")
    if body.sections is not None and not body.sections:
        raise HTTPException(status_code=422, detail="Tick at least one section.")


@router.post("", status_code=201, dependencies=[Depends(rate_limited)])
async def create_study(body: CreateBody, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await _flags(session, user)
    _check_inputs(body)
    from app.price_action.zones.store import normalise_key
    try:
        key = normalise_key(body.instrument)
    except ValueError:
        key = "*"
    if key == "*":
        raise HTTPException(status_code=422, detail="Open a chart of one symbol, then save the study.")
    exchange, _, symbol = key.partition(":")
    tenant_id, user_id = int(user.tenant_id), int(user.id)
    now = datetime.now(UTC).replace(microsecond=0)
    tfs = S.tf_order(body.timeframes)
    ticked = set(body.sections) if body.sections is not None else set(S.SECTIONS)
    frames = await S.frames_for(session, user, key, tfs, now)
    last = S.last_end(frames, now)
    zones = await S.zones_at(session, user, key, last or now)
    ctx = await R._context(session, key, last) if last is not None else None
    from app.journal.settings import load as load_journal_settings
    rules = list((await load_journal_settings(session, user)).checklist_rules)
    from app.study import plan_sections as PS
    plan_on = bool({"trade_plan", "scenarios", "similar_setups", "option_context"} & ticked)
    resolved = await PS.resolve_plan(session, user, exchange, symbol, body.plan.model_dump() if body.plan else None, now) if plan_on else None
    plan_legs = (resolved or {}).get("legs") if resolved and not resolved.get("reason") else None
    kind = await S.instrument_kind(session, exchange, symbol)
    from app.study import research_sections as RS
    inputs = S.StudyInputs(
        created_at=now,
        key=key,  # gitleaks:allow - the study's own idempotency-key variable, not a secret
        instrument_kind=kind, timeframes=tfs,
        sections=list(body.sections) if body.sections is not None else list(S.SECTIONS), frames=frames, zones=zones,
        daily_context=ctx, quote=await S.live_quote(session, user, exchange, symbol),
        drawings=await S.own_drawings(session, user, exchange, symbol),
        visible={tf: (r.start, r.end) for tf, r in (body.visible or {}).items()},
        title=(body.title or "").strip() or None, notes=body.notes or None, checklist_rules=rules,
        checklist_answers=list(body.checklist or []),
        ai_card=await sections.ai_card_read(session, user, symbol, tfs, now) if "ai_card" in ticked else None,
        option_context=await sections.option_context_read(session, user, exchange, symbol, plan_legs) if "option_context" in ticked else None,
        trade_plan=resolved if {"trade_plan", "scenarios"} & ticked else None,
        what_if=await PS.what_if_read(session, user) if "scenarios" in ticked else [],
        pre_trade_check=await PS.check_card_read(user, symbol, [c.model_dump() for c in body.check_cards or []], now)
        if "pre_trade_check" in ticked else None,
        similar_setups=await PS.similar_read(session, user, resolved, now) if "similar_setups" in ticked else None,
        results=await RS.results_read(session, user, kind, symbol, now) if "results" in ticked else None,      # INV-A item 5
        news=await RS.news_read(session, user, symbol, now) if "news" in ticked else None)
    snap = await pal._in_slot(session, user_id, S.assemble, inputs)       # the reads above are done; the build runs off-loop
    data = S.canonical(snap)
    try:
        S.check_size(data)
    except S.StudyTooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from None
    row = store.new_row(tenant_id, user_id, snap, data, S.READING_SOURCE)
    session.add(row)
    await session.flush()
    await write_audit_log(session, tenant_id, user_id, "study_saved", f"study #{row.id}: {len(data)} bytes")
    await session.commit()
    return store.summary(row)


@router.get("")
async def list_studies(symbol: str | None = Query(default=None, max_length=60), date_from: date | None = None,
                       date_to: date | None = None, limit: int = Query(default=50, ge=1, le=store.LIST_MAX),
                       offset: int = Query(default=0, ge=0), user: User = Depends(get_current_user),
                       session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await _flags(session, user)
    return await store.list_own(session, user.tenant_id, user.id, symbol=symbol, date_from=date_from, date_to=date_to,
                                limit=limit, offset=offset)


@router.get("/{study_id}")
async def get_study(study_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await _flags(session, user)
    row = await store.get_own(session, user.tenant_id, user.id, study_id)
    return {**store.summary(row), "snapshot": store.snapshot_of(row)}


@router.get("/{study_id}/json")
async def download_json(study_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> Response:
    await _flags(session, user)
    row = await store.get_own(session, user.tenant_id, user.id, study_id)
    return Response(store.export_bytes(row), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{store.file_name(row, "json")}"'})


@router.get("/{study_id}/pdf", dependencies=[Depends(pdf_rate_limited)])
async def download_pdf(study_id: int, cvd: bool = False, user: User = Depends(get_current_user),
                       session: AsyncSession = Depends(get_session)) -> Response:
    """M77 SX-3: the study as an A4 PDF, rebuilt from the stored snapshot (same study = same bytes). `cvd`: his
    colour-vision setting (stored in his browser), so the seller / buyer colours match his screen."""
    await _flags(session, user)
    row = await store.get_own(session, user.tenant_id, user.id, study_id)
    snap, name = store.snapshot_of(row), store.file_name(row, "pdf")
    await session.close()                                                # the build runs in a worker thread
    try:
        data = await asyncio.to_thread(study_pdf, snap, cvd=cvd)
    except PdfTooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from None
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/{study_id}/png", dependencies=[Depends(png_rate_limited)])
async def download_png(study_id: int, tf: Timeframe | None = None, cvd: bool = False, user: User = Depends(get_current_user),
                       session: AsyncSession = Depends(get_session)) -> Response:
    """M77 SX-4: the study's charts as a PNG - every timeframe in one phone-friendly column, or one chart (`tf`)."""
    await _flags(session, user)
    row = await store.get_own(session, user.tenant_id, user.id, study_id)
    snap = store.snapshot_of(row)
    name = store.file_name(row, "png") if tf is None else store.file_name(row, "png").removesuffix(".png") + f"-{tf}.png"
    await session.close()                                                # the build runs in a worker thread
    try:
        data = await asyncio.to_thread(study_png, snap, cvd=cvd) if tf is None else await asyncio.to_thread(chart_png, snap, tf, cvd=cvd)
    except NoSuchChart:
        raise HTTPException(status_code=404, detail="This study has no chart for that timeframe. Save it with the Charts section ticked.") from None
    except PngTooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from None
    return Response(data, media_type="image/png", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/{study_id}/csv")
async def download_csv(study_id: int, table: str | None = Query(default=None, pattern=r"^[a-z_]+(-[0-9a-z]+)?$", max_length=40),
                       user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> Response:
    """M77 SX-5: the study's tables as CSV - one table (`table`) or all of them in a ZIP."""
    await _flags(session, user)
    row = await store.get_own(session, user.tenant_id, user.id, study_id)
    snap = store.snapshot_of(row)
    stem = store.file_name(row, "csv").removesuffix(".csv")
    try:
        if table is None:
            return Response(zip_all(snap, stem), media_type="application/zip",
                            headers={"Content-Disposition": f'attachment; filename="{stem}-tables.zip"'})
        return Response(table_csv(snap, table), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{stem}-{table}.csv"'})
    except NoSuchTable:
        raise HTTPException(status_code=404, detail="This study has no such table. Save it with that section ticked.") from None


@router.delete("/{study_id}")
async def delete_study(study_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await _flags(session, user)
    await store.delete_own(session, user.tenant_id, user.id, study_id)
    await write_audit_log(session, user.tenant_id, user.id, "study_deleted", f"study #{study_id}")
    await session.commit()
    return {"deleted": True}


__all__ = ["router", "FLAG", "CreateBody"]
