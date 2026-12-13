from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, require_trader
from app.auth.scopes import require_scope
from app.core.rate_limit import analysis_rate_limit
from app.custom_strategies import versioning
from app.custom_strategies.resolver import CUSTOM_PREFIX
from app.db.models import CustomStrategyRecord, StrategyVersionRecord, User
from app.db.session import get_session
from app.plans.limits import check_can_add_custom_strategy, load_tenant
from app.strategy_engine.declarative import CustomStrategyConfig, DeclarativeStrategy, OwnCustomStrategyConfig
from app.strategy_engine.nlu_parser import ParseResult, parse_strategy_description

router = APIRouter(prefix="/api/custom-strategies", tags=["custom-strategies"])


def _is_v2(record: CustomStrategyRecord) -> bool:
    """SFC P5: an `atp.strategy/2` strategy (built in the chart's builder) is served by /api/strategies/v2 only; the v1
    routes neither list nor read it (its config is not a v1 config)."""
    return '"atp.strategy/2"' in (record.config_json or "")[:200]


class ParseStrategyRequest(BaseModel):
    text: str
    name: str = "Parsed Strategy"


@router.post("/parse", response_model=ParseResult, dependencies=[Depends(analysis_rate_limit)])    # M55 O2: signed in
async def parse_strategy_text(request: ParseStrategyRequest) -> ParseResult:
    """Turns a plain-English strategy description into a pre-filled Strategy Builder config for
    the user to review and edit - a deterministic, rule-based parser (see
    app/strategy_engine/nlu_parser.py for exactly what it recognizes), not a call to an external
    AI provider (none is configured). Pure function of its input, no persistence: the caller
    still has to review the result and POST it to "" (create_custom_strategy) to actually save
    it, exactly like manually building one in the condition editor.
    """
    return parse_strategy_description(request.text, name=request.name)


class DraftRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.post("/draft")
async def draft_from_words(request: DraftRequest, user: User = Depends(get_current_user)) -> dict[str, Any]:
    """SB-UX SU1: the stepped builder's plain-words box. ONE parser - the Copilot's strategy builder (`sb.build`, fixed
    rules, no model) - turns the trader's words into a DRAFT made of AiAlgoDesk's building blocks. Every value the words do not
    state stays empty (listed in `asks`); no stop, target or minimum R:R is filled in (DEF-0: the builder's own boxes,
    blank = off). Nothing is saved: the trader reviews the draft in the flow and saves it himself."""
    from app.ai import strategy_builder as sb
    from app.ai.copilot_chat import builder_symbol
    return sb.build(request.text, builder_symbol(request.text), None).as_dict()


def _validate_or_400(config: CustomStrategyConfig) -> None:
    """Validates the rule set by actually constructing a DeclarativeStrategy from it - catches
    e.g. an indicator/period combination that can't run, at save time rather than at first use.
    """
    try:
        DeclarativeStrategy("custom:validation", config)
    except (ValueError, ValidationError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class CustomStrategyResponse(BaseModel):
    id: int
    strategy_id: str
    config: CustomStrategyConfig
    live_version_id: Optional[int]
    created_at: str
    updated_at: str

    @classmethod
    def from_record(cls, record: CustomStrategyRecord) -> "CustomStrategyResponse":
        return cls(
            id=record.id,
            strategy_id=f"{CUSTOM_PREFIX}{record.id}",
            config=CustomStrategyConfig.model_validate_json(record.config_json),
            live_version_id=record.live_version_id,
            created_at=record.created_at.isoformat(),
            updated_at=record.updated_at.isoformat(),
        )


class StrategyVersionResponse(BaseModel):
    version_number: int
    config: CustomStrategyConfig
    source: str
    status: str
    created_at: str

    @classmethod
    def from_record(cls, record: StrategyVersionRecord) -> "StrategyVersionResponse":
        return cls(
            version_number=record.version_number,
            config=CustomStrategyConfig.model_validate_json(record.config_json),
            source=record.source, status=record.status, created_at=record.created_at.isoformat(),
        )


@router.post("", response_model=CustomStrategyResponse, status_code=201, dependencies=[Depends(require_scope("strategies:write"))])
async def create_custom_strategy(
    config: OwnCustomStrategyConfig,
    user: User = Depends(require_trader),
    session: AsyncSession = Depends(get_session),
) -> CustomStrategyResponse:
    """Saves a new strategy for this tenant, as immutable version 1 - see PUT/rollback below for
    how later edits are versioned rather than overwritten."""
    _validate_or_400(config)
    await check_can_add_custom_strategy(session, await load_tenant(session, user.tenant_id))

    record = CustomStrategyRecord(
        tenant_id=user.tenant_id, user_id=user.id, name=config.name, config_json=config.model_dump_json()
    )
    session.add(record)
    await session.flush()
    await versioning.create_version(session, record, config, user, source="created")
    await session.refresh(record)
    return CustomStrategyResponse.from_record(record)


@router.get("", response_model=List[CustomStrategyResponse])
async def list_custom_strategies(
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
) -> List[CustomStrategyResponse]:
    rows = await session.scalars(
        select(CustomStrategyRecord)
        .where(CustomStrategyRecord.tenant_id == user.tenant_id)
        .order_by(CustomStrategyRecord.created_at.desc())
    )
    return [CustomStrategyResponse.from_record(r) for r in rows if not _is_v2(r)]


async def _get_owned_or_404(strategy_id: int, user: User, session: AsyncSession) -> CustomStrategyRecord:
    record = await session.get(CustomStrategyRecord, strategy_id)
    if record is None or record.tenant_id != user.tenant_id or _is_v2(record):
        raise HTTPException(status_code=404, detail="Unknown custom strategy")
    return record


@router.get("/{strategy_id}", response_model=CustomStrategyResponse)
async def get_custom_strategy(
    strategy_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
) -> CustomStrategyResponse:
    record = await _get_owned_or_404(strategy_id, user, session)
    return CustomStrategyResponse.from_record(record)


@router.delete("/{strategy_id}", status_code=204, dependencies=[Depends(require_scope("strategies:write"))])
async def delete_custom_strategy(
    strategy_id: int, user: User = Depends(require_trader), session: AsyncSession = Depends(get_session),
) -> None:
    record = await _get_owned_or_404(strategy_id, user, session)
    await session.delete(record)
    await session.commit()


@router.put("/{strategy_id}", response_model=CustomStrategyResponse, dependencies=[Depends(require_scope("strategies:write"))])
async def update_custom_strategy(
    strategy_id: int, config: OwnCustomStrategyConfig,
    user: User = Depends(require_trader), session: AsyncSession = Depends(get_session),
) -> CustomStrategyResponse:
    """Edits a strategy by appending a new immutable version and repointing the live pointer at
    it - the previous version's config_json is never touched, only its `status` (LIVE ->
    ARCHIVED). See GET .../versions for the full history and POST .../versions/{n}/rollback to
    go back to an earlier one.
    """
    record = await _get_owned_or_404(strategy_id, user, session)
    _validate_or_400(config)
    await versioning.create_version(session, record, config, user, source="user_edit")
    await session.refresh(record)
    return CustomStrategyResponse.from_record(record)


@router.get("/{strategy_id}/versions", response_model=List[StrategyVersionResponse])
async def list_strategy_versions(
    strategy_id: int, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
) -> List[StrategyVersionResponse]:
    await _get_owned_or_404(strategy_id, user, session)
    rows = await versioning.list_versions(session, strategy_id)
    return [StrategyVersionResponse.from_record(r) for r in rows]


@router.post("/{strategy_id}/versions/{version_number}/rollback", response_model=CustomStrategyResponse, dependencies=[Depends(require_scope("strategies:write"))])
async def rollback_strategy_version(
    strategy_id: int, version_number: int,
    user: User = Depends(require_trader), session: AsyncSession = Depends(get_session),
) -> CustomStrategyResponse:
    """Makes an earlier version live again - by appending a brand-new version whose content
    matches the target one (source="rollback"), never by resurrecting or mutating the old row.
    The history keeps growing forward even when the *config* goes backward.
    """
    record = await _get_owned_or_404(strategy_id, user, session)
    target = await versioning.get_version(session, strategy_id, version_number)
    if target is None:
        raise HTTPException(status_code=404, detail=f"Unknown version {version_number} for this strategy")

    config = CustomStrategyConfig.model_validate_json(target.config_json)
    await versioning.create_version(session, record, config, user, source="rollback")
    await session.refresh(record)
    return CustomStrategyResponse.from_record(record)
