"""AMW-BOT B1: load the AMW A1 engine from the private package (`atp_private.amw_a1.get_provider()`), with the same checks as
the signal engine's loader (app/engine_provider/loader.py): absent or broken -> None with a plain reason; it must follow AiAlgoDesk's
engine interface (`TradeEngineProvider`, INTERFACE_VERSION). The only module of AiAlgoDesk that names `atp_private.amw_a1`; nothing
else in AiAlgoDesk is affected when it is missing. The existing trade_engine / SRV2 / chart_analyze paths are not touched."""
from __future__ import annotations

import importlib
import logging
from typing import Any

from app.engine_provider.contract import INTERFACE_VERSION, TradeEngineProvider

logger = logging.getLogger(__name__)

MODULE = "atp_private.amw_a1"
REASON_ABSENT = "the AMW A1 engine is not installed on this server"
TEXT_MAX = 120

_UNSET = object()
_cached: Any = _UNSET
_override: Any = _UNSET
_reason = REASON_ABSENT


def _clean(value: object) -> str:
    return "".join(ch for ch in str(value) if ch.isprintable())[:TEXT_MAX]


def _refused(reason: str) -> TradeEngineProvider | None:
    global _reason
    _reason = reason
    return None


def _import() -> TradeEngineProvider | None:
    try:
        module = importlib.import_module(MODULE)
    except ImportError as exc:
        missing = getattr(exc, "name", None) or ""
        if isinstance(exc, ModuleNotFoundError) and (missing == "atp_private" or missing == MODULE):
            return _refused(REASON_ABSENT)
        logger.warning("%s could not be imported (%s); the AMW A1 bot stays off", MODULE, exc.__class__.__name__)
        return _refused(f"the AMW A1 engine could not be imported ({exc.__class__.__name__})")
    except Exception as exc:  # noqa: BLE001 - a broken private package must not break AiAlgoDesk
        logger.warning("%s failed while importing (%s); the AMW A1 bot stays off", MODULE, exc.__class__.__name__)
        return _refused(f"the AMW A1 engine failed while importing ({exc.__class__.__name__})")
    factory = getattr(module, "get_provider", None)
    if not callable(factory):
        return _refused("the AMW A1 engine has no get_provider()")
    try:
        provider = factory()
    except Exception as exc:  # noqa: BLE001 - a broken private package must not break AiAlgoDesk
        logger.warning("%s failed to start (%s); the AMW A1 bot stays off", MODULE, exc.__class__.__name__)
        return _refused(f"the AMW A1 engine failed to start ({exc.__class__.__name__})")
    if not isinstance(provider, TradeEngineProvider):
        return _refused("the AMW A1 engine does not match AiAlgoDesk's engine interface")
    if getattr(provider, "interface", None) != INTERFACE_VERSION:
        return _refused(f"the AMW A1 engine implements interface {_clean(getattr(provider, 'interface', None))}, "
                        f"this release supports {INTERFACE_VERSION}")
    logger.info("AMW A1 engine loaded: %s %s", _clean(provider.name), _clean(provider.version))
    return provider


def load() -> TradeEngineProvider | None:
    """The installed AMW A1 engine, or None. Imported once per process."""
    global _cached
    if _override is not _UNSET:
        return _override
    if _cached is _UNSET:
        _cached = _import()
    return _cached


def available() -> bool:
    return load() is not None


def reason() -> str:
    """Why the engine is off (meaningful only when load() is None)."""
    return REASON_ABSENT if _override is not _UNSET else _reason


def describe() -> dict[str, Any]:
    engine = load()
    if engine is None:
        return {"available": False, "reason": reason()}
    return {"available": True, "name": _clean(engine.name), "version": _clean(engine.version), "timeframes": list(engine.timeframes)}


def set_for_tests(provider: Any) -> None:
    global _override
    _override = provider


def reset_for_tests() -> None:
    global _override, _cached, _reason
    _override, _cached, _reason = _UNSET, _UNSET, REASON_ABSENT
