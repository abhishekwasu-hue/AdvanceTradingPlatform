"""Analyze a chart: the API (docs/design/CHART_ANALYZE.md §5). Behind the `chart_analyze` flag: while it is off for the
caller's organisation every route below answers the platform's standard 503 with `X-Feature-Disabled: chart_analyze`.

- `GET    /api/chart-analyze/status`              what the page needs: engine installed?, limits used, upload rules
- `POST   /api/chart-analyze/items`               multipart: `file` (PNG / JPEG) OR `link`, and `mode` -> one stored item;
                                                  mode `hybrid` (flag chart_analyze_hybrid as well) also takes the
                                                  OPTIONAL `symbol` and `timeframe` the user types (M84: an empty one
                                                  is read from the chart's printed header; his value wins)
- `GET    /api/chart-analyze/items`               the caller's history (newest first)
- `GET    /api/chart-analyze/items/{id}`          one item with its result
- `GET    /api/chart-analyze/items/{id}/image`    the stored (cleaned) image, private, never cached by a proxy
- `POST   /api/chart-analyze/items/{id}/analyze`  runs the analysis: AI only, or hybrid (M59 CR-4: AiAlgoDesk's own structure
                                                  reading of the stored candles for the pick, then the engine's AI part
                                                  when it has the hybrid entry point). M84: an optional JSON body
                                                  `{symbol, timeframe}` fills a value asked for, or changes one on a
                                                  finished analysis (a new analysis of the same picture)
- `GET    /api/chart-analyze/items/{id}/reading.png` a hybrid item's annotated chart of AiAlgoDesk's reading (the download),
                                                  drawn by code from the candles stored with the result
- `GET    /api/chart-analyze/items/{id}/strikes`  the option strikes the caller's OWN deployment settings work out to
                                                  at the setup's trigger level (flagged "from your settings"; reads only;
                                                  flag chart_analyze_strikes as well)
- `DELETE /api/chart-analyze/items/{id}`          deletes the image and the result at once
- `POST   /api/chart-analyze/items/{id}/share`    a new organisation-only link to the caller's own finished analysis
- `DELETE /api/chart-analyze/items/{id}/share`    stops the link (flag chart_analyze_share as well, both)
- `GET    /api/chart-analyze/shared/{token}`      the structure-only copy behind a link (no name, no price, no date, no
                                                  picture), for a logged-in member of the owner's organisation only
- `GET/PUT /api/admin/chart-analyze/settings`     SUPER_ADMIN (MFA): sizes, retention, limits, cost caps
Every item route reads the caller's own rows only (tenant AND user). Upload, link and analyze share a per-user rate
limit from the settings. Nothing here places, proposes or changes an order.
"""
import asyncio
import weakref
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Path, Query, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, require_mfa_session, require_role
from app.chart_analyze import (
    FLAG,
    HYBRID_FLAG,
    SHARE_FLAG,
    STRIKES_FLAG,
    contract,
    hybrid,
    imaging,
    limits,
    linkfetch,
    reading_png,
    service,
    share,
    storage,
    strikes,
)
from app.chart_analyze import provider as engine_provider
from app.chart_analyze import settings as settings_mod
from app.core.enums import UserRole
from app.core.rate_limit import charge_user
from app.db.models import Tenant, User
from app.db.session import get_session
from app.platform.controls import flag_enabled, require_flag

router = APIRouter(prefix="/api/chart-analyze", tags=["chart-analyze"])
admin_router = APIRouter(prefix="/api/admin/chart-analyze", tags=["admin"], dependencies=[Depends(require_role()), Depends(require_mfa_session)])

RATE_NAME = "chart_analyze"
STRIKES_SYMBOL = r"^[A-Za-z0-9 &._:-]{1,40}$"
READ_CHUNK = 64 * 1024
# Process resource guard (not a plan limit): image decodes running at once in one API process. The gate is taken on the
# event loop BEFORE a thread is used, so waiting decodes never sit in anyio's shared worker threads. One gate per event
# loop (an asyncio.Semaphore belongs to the loop it first waits on).
DECODE_SLOTS = 2
_DECODE_GATES: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = weakref.WeakKeyDictionary()


def _decode_gate() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    gate = _DECODE_GATES.get(loop)
    if gate is None:
        gate = _DECODE_GATES[loop] = asyncio.Semaphore(DECODE_SLOTS)
    return gate


class ChangeBody(BaseModel):
    """M84: the values the user types in place on a hybrid analysis (each optional)."""
    symbol: str | None = Field(default=None, max_length=40)
    timeframe: str | None = Field(default=None, max_length=8)


class SettingsBody(BaseModel):
    values: Dict[str, Any] = Field(default_factory=dict, max_length=len(settings_mod.DEFAULTS))


async def _gate(session: AsyncSession, user: User) -> Dict[str, Any]:
    await require_flag(session, FLAG, user.tenant_id)
    return await settings_mod.load(session)


def _is_admin(user: User) -> bool:
    return user.role == UserRole.SUPER_ADMIN.value


async def _hybrid_gate(session: AsyncSession, user: User) -> None:
    """Hybrid needs its own flag: off -> one plain line for a user; the admin also reads the flag and where it is."""
    if not await flag_enabled(session, HYBRID_FLAG, user.tenant_id):
        raise HTTPException(status_code=409, detail=hybrid.off_detail(admin=_is_admin(user)))


def _hybrid_status(on: bool, admin: bool) -> dict[str, Any]:
    ai_part = engine_provider.supports_hybrid(engine_provider.load())
    out: dict[str, Any] = {"on": on, "label": hybrid.LABEL_CODE_AI if ai_part else hybrid.LABEL_CODE, "ai_part": ai_part,
                           "timeframes": [{"id": tf, "label": hybrid.tf_label(tf)} for tf in hybrid.TIMEFRAMES],
                           "note": hybrid.SIDE_BY_SIDE, "message": None if on else hybrid.OFF_MESSAGE}
    if not on and admin:
        out["admin"] = hybrid.off_detail(admin=True)["admin"]
    return out


async def _tenant(session: AsyncSession, user: User) -> Tenant:
    tenant = await session.get(Tenant, user.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=404, detail="Unknown organisation")
    return tenant


async def _rate(user: User, settings: Dict[str, Any]) -> None:
    await charge_user(RATE_NAME, user.id, int(settings["rate_limit_per_minute"]), 60, 1)


def _unreadable(reason: str) -> HTTPException:
    return HTTPException(status_code=422, detail={"message": linkfetch.SCREENSHOT_MESSAGE, "reason": reason, "code": "link_unreadable"})


async def _read_upload(file: UploadFile, settings: Dict[str, Any]) -> bytes:
    """Reads at most the size limit plus one byte, so an oversize upload is refused without holding all of it."""
    limit = int(settings["max_image_bytes"])
    data = bytearray()
    while True:
        chunk = await file.read(READ_CHUNK)
        if not chunk:
            break
        data.extend(chunk)
        if len(data) > limit:
            imaging.check_size(len(data), settings)
    return bytes(data)


@router.get("/status")
async def status(user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> Dict[str, Any]:
    settings = await _gate(session, user)
    tenant = await _tenant(session, user)
    hybrid_on = await flag_enabled(session, HYBRID_FLAG, user.tenant_id)
    hybrid_info = _hybrid_status(hybrid_on, _is_admin(user))
    # A1: the admin also sees why the engine is missing and the owner's install steps; a user only "not available".
    return {"enabled": True, "engine": engine_provider.describe(admin=_is_admin(user)),
            "modes": {"image_only": True, "hybrid": hybrid_on}, "hybrid_note": hybrid_info["message"] or hybrid_info["note"],
            "hybrid": hybrid_info, "mode_labels": {"image_only": hybrid.LABEL_AI_ONLY, "hybrid": hybrid_info["label"]},
            "limits": await limits.usage(session, user, tenant, settings),
            "upload": {"types": ["image/png", "image/jpeg"], "max_bytes": int(settings["max_image_bytes"]),
                       "max_width": int(settings["max_image_width"]), "max_height": int(settings["max_image_height"])},
            "retention_days": int(settings["retention_days"]),
            "label": contract.IMAGE_ONLY_LABEL, "disclaimer": contract.DISCLAIMER, "link_message": linkfetch.SCREENSHOT_MESSAGE}


@router.post("/items", status_code=201)
async def add_item(file: Optional[UploadFile] = File(default=None), link: Optional[str] = Form(default=None, max_length=linkfetch.MAX_URL_LENGTH),
                   mode: str = Form(default="image_only"), symbol: str | None = Form(default=None, max_length=40),
                   timeframe: str | None = Form(default=None, max_length=8), user: User = Depends(get_current_user),
                   session: AsyncSession = Depends(get_session)) -> Dict[str, Any]:
    settings = await _gate(session, user)
    if mode not in service.MODES:
        raise HTTPException(status_code=422, detail={"message": "mode must be image_only or hybrid", "code": "bad_mode"})
    pick: dict[str, str | None] | None = None
    if mode == "hybrid":
        # M84: the symbol and timeframe are optional overrides (an empty one is read from the chart's printed header);
        # nothing priced is ever read from the picture.
        await _hybrid_gate(session, user)
        try:
            pick = hybrid.check_override(symbol, timeframe)
        except hybrid.PickError as exc:
            raise HTTPException(status_code=422, detail={"message": str(exc), "code": exc.code}) from None
    has_file = file is not None and bool(file.filename or file.size)
    has_link = bool((link or "").strip())
    # AN-1 (owner 5 Nov): a symbol and timeframe picked by search, with no picture - AiAlgoDesk draws its own candle chart.
    atp_chart = not has_file and not has_link and bool((symbol or "").strip()) and bool((timeframe or "").strip())
    if not atp_chart and has_file == has_link:
        raise HTTPException(status_code=422, detail={"message": "Send one chart: an image file, a link, or a symbol and timeframe.",
                                                     "code": "one_source"})
    if atp_chart and pick is None:
        try:
            pick = hybrid.check_override(symbol, timeframe)
        except hybrid.PickError as exc:
            raise HTTPException(status_code=422, detail={"message": str(exc), "code": exc.code}) from None
    await _rate(user, settings)
    tenant = await _tenant(session, user)
    # Early, unlocked: a refused user costs nothing. Then the read transaction ends here, so no connection or lock is held
    # while the upload is read, the link fetched or the image decoded; the add re-checks under its lock before inserting.
    await limits.check_can_add(session, user, tenant, settings)
    await session.commit()          # ends the read-only transaction (nothing written); loaded objects stay usable
    source_host: Optional[str] = None
    try:
        if atp_chart and pick is not None:
            raw, source = await _atp_picture(session, user, pick), "atp"
        elif has_file and file is not None:
            raw = await _read_upload(file, settings)
            source = "upload"
        else:
            try:
                fetched = await linkfetch.fetch_image(link or "", settings)
            except linkfetch.LinkUnreadable as exc:
                raise _unreadable(exc.reason) from None
            raw, source, source_host = fetched.data, "link", fetched.target.source_host
        clean = await _decode(raw, settings)
    except imaging.ImageRejected as exc:
        if has_file:
            raise HTTPException(status_code=exc.status, detail={"message": str(exc), "code": "image_rejected"}) from None
        raise _unreadable(str(exc)) from None
    try:
        row = await service.add_item(session, user, tenant, settings, clean, mode=mode, source=source, source_host=source_host, pick=pick)
    except storage.StorageUnavailable:
        raise HTTPException(status_code=503, detail={"message": "Chart storage is not available on this server. Ask the administrator.",
                                                     "code": "storage_unavailable"}) from None
    return service.as_dict(row)


async def _atp_picture(session: AsyncSession, user: User, pick: dict[str, str | None]) -> bytes:
    """AN-1: AiAlgoDesk's own candle chart of the picked symbol / timeframe (the stored candles, else the user's own broker
    candles - the Advanced analysis' own read), drawn plain: candles, price scale and the title only, no reading on it,
    so "AI only" reads the picture as it would read an upload. Unreadable -> 422 with the read's own sentence."""
    from app.chart_analyze import reading_png
    try:
        reading = await hybrid.read(session, user, {"symbol": str(pick["symbol"]), "timeframe": str(pick["timeframe"])})
    except hybrid.ReadingUnavailable as exc:
        raise HTTPException(status_code=422, detail={"message": str(exc), "code": "reading_unavailable"}) from None
    plain = {"bars": reading.get("bars") or [], "symbol": reading.get("symbol"), "timeframe_label": reading.get("timeframe_label")}
    try:
        return await run_in_threadpool(reading_png.render, plain)
    except ValueError:
        raise HTTPException(status_code=422, detail={"message": "AiAlgoDesk holds no candles of this symbol and timeframe yet.",
                                                     "code": "reading_unavailable"}) from None


async def _decode(raw: bytes, settings: Dict[str, Any]) -> imaging.CleanImage:
    """The CPU-bound decode in a worker thread, at most DECODE_SLOTS at a time in this process (a large image takes
    about a second and some hundred MB while it is decoded), so the event loop never stalls on it."""
    async with _decode_gate():
        return await run_in_threadpool(imaging.sanitize, raw, settings)


@router.get("/items")
async def list_items(limit: int = 50, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> Dict[str, Any]:
    await _gate(session, user)
    return {"items": await service.history(session, user, limit)}


@router.get("/items/{item_id}")
async def get_item(item_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> Dict[str, Any]:
    await _gate(session, user)
    return service.as_dict(await service.own(session, user, item_id))


@router.get("/items/{item_id}/image")
async def get_image(item_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> Response:
    await _gate(session, user)
    row = await service.own(session, user, item_id)
    data = storage.read(row.image_path or "")
    if data is None:                       # the row is the caller's, its file is gone (retention ran, or the store was lost)
        raise HTTPException(status_code=410, detail={"message": "The chart image is no longer stored.", "code": "image_gone"})
    return Response(content=data, media_type="image/png",
                    headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
                             "Content-Disposition": f'inline; filename="chart-{row.id}.png"'})


@router.post("/items/{item_id}/analyze")
async def analyze(item_id: int, body: ChangeBody | None = Body(default=None), user: User = Depends(get_current_user),
                  session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    settings = await _gate(session, user)
    change: dict[str, str | None] | None = None
    if (await service.own(session, user, item_id)).mode == "hybrid":
        await _hybrid_gate(session, user)
        if body is not None:
            try:
                change = hybrid.check_override(body.symbol, body.timeframe)
            except hybrid.PickError as exc:
                raise HTTPException(status_code=422, detail={"message": str(exc), "code": exc.code}) from None
    await _rate(user, settings)
    tenant = await _tenant(session, user)
    return service.as_dict(await service.analyze(session, user, tenant, settings, item_id, change=change))


@router.get("/items/{item_id}/reading.png")
async def reading_image(item_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> Response:
    """The caller's own hybrid analysis: AiAlgoDesk's reading drawn by code on the candles stored with the result (the same
    picture as on the page). Reads only; the flag chart_analyze_hybrid as well."""
    await _gate(session, user)
    await _hybrid_gate(session, user)
    row = await service.own(session, user, item_id)
    done = service.as_dict(row).get("hybrid") if row.mode == "hybrid" else None
    if not isinstance(done, dict) or not isinstance(done.get("reading"), dict):
        raise HTTPException(status_code=409, detail={"message": "This chart has no advanced analysis yet.", "code": "not_analysed"})
    try:
        png = await run_in_threadpool(reading_png.render, done["reading"])
    except ValueError:
        raise HTTPException(status_code=410, detail={"message": "AiAlgoDesk's reading has no candles to draw.", "code": "image_gone"}) from None
    symbol = "".join(ch for ch in str(done["reading"].get("symbol") or "chart") if ch.isalnum())[:20] or "chart"
    tf = "".join(ch for ch in str(done["reading"].get("timeframe") or "") if ch.isalnum())[:4]
    return Response(content=png, media_type="image/png",
                    headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
                             "Content-Disposition": f'inline; filename="aialgodesk-reading-{symbol}-{tf}-{row.id}.png"'})


@router.get("/items/{item_id}/strikes")
async def item_strikes(item_id: int, symbol: Optional[str] = Query(default=None, max_length=40, pattern=STRIKES_SYMBOL),
                       user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> Dict[str, Any]:
    """Option strikes from the caller's own settings for this analysis (`symbol` overrides the symbol read from the picture).
    Reads only: the analysis never picks a strike, and nothing here creates or changes an order. Needs its own flag too."""
    await _gate(session, user)
    await require_flag(session, STRIKES_FLAG, user.tenant_id)
    row = await service.own(session, user, item_id)
    result = service.as_dict(row).get("result")
    if not isinstance(result, dict):
        raise HTTPException(status_code=409, detail={"message": "This chart is not analysed yet.", "code": "not_analysed"})
    return await strikes.for_result(session, user.tenant_id, result, symbol_override=symbol)


@router.post("/items/{item_id}/share")
async def share_item(item_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> Dict[str, Any]:
    """A new link to the caller's own finished analysis that only logged-in members of the same organisation can open,
    for `share_expiry_days`; an older link stops working. What it opens is structure only (share.py)."""
    settings = await _gate(session, user)
    await require_flag(session, SHARE_FLAG, user.tenant_id)
    await _rate(user, settings)
    return await service.start_sharing(session, user, item_id, settings)


@router.delete("/items/{item_id}/share")
async def unshare_item(item_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> Dict[str, Any]:
    """Stops the link at once. Always allowed while chart_analyze is on (stopping a share never needs the share flag)."""
    await _gate(session, user)
    return await service.stop_sharing(session, user, item_id)


@router.get("/shared/{token}")
async def shared_item(token: str = Path(max_length=share.TOKEN_MAX), user: User = Depends(get_current_user),
                      session: AsyncSession = Depends(get_session)) -> Dict[str, Any]:
    await _gate(session, user)
    await require_flag(session, SHARE_FLAG, user.tenant_id)
    return await service.open_shared(session, user, token)


@router.delete("/items/{item_id}")
async def delete_item(item_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session)) -> Dict[str, Any]:
    settings = await _gate(session, user)
    await service.delete_item(session, user, item_id, settings)
    return {"deleted": item_id}


@admin_router.get("/settings")
async def get_settings(session: AsyncSession = Depends(get_session)) -> Dict[str, Any]:
    return {"settings": await settings_mod.load(session), "defaults": settings_mod.DEFAULTS}


@admin_router.put("/settings")
async def put_settings(body: SettingsBody, user: User = Depends(require_role()), session: AsyncSession = Depends(get_session)) -> Dict[str, Any]:
    try:
        return {"settings": await settings_mod.save(session, user, body.values), "defaults": settings_mod.DEFAULTS}
    except settings_mod.SettingsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
