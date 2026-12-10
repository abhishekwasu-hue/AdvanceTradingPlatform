"""AMW-BOT B1 (owner 2 Dec): app/amw_a1/loader.py loads `atp_private.amw_a1` with the signal engine loader's checks. A synthetic
double stands in for the private package (public CI never needs atp-private): absent -> None with a plain reason; broken, no
get_provider(), the wrong interface -> None with its reason; a good provider is loaded and described. Only the loader names
the private package, and the package touches no order path."""
import ast
import sys
import types
from datetime import UTC, datetime, time
from pathlib import Path

import pytest

from app.amw_a1 import loader
from app.engine_provider import contract as C

PACKAGE = Path(__file__).resolve().parents[1] / "app" / "amw_a1"


class Double:
    name, version, interface, timeframes = "amw_a1", "0.9.2", C.INTERFACE_VERSION, ("1h", "15m", "5m")

    def read(self, request):
        return C.EngineResult(interface=C.INTERFACE_VERSION, version=self.version)


@pytest.fixture(autouse=True)
def _reset():
    loader.reset_for_tests()
    yield
    loader.reset_for_tests()


def _install(monkeypatch, module):
    parent = types.ModuleType("atp_private")
    parent.__path__ = []
    monkeypatch.setitem(sys.modules, "atp_private", parent)
    monkeypatch.setitem(sys.modules, "atp_private.amw_a1", module)


def test_absent_is_a_plain_reason_never_a_crash(monkeypatch):
    monkeypatch.setitem(sys.modules, "atp_private", None)
    assert loader.load() is None and loader.reason() == loader.REASON_ABSENT
    assert loader.describe() == {"available": False, "reason": loader.REASON_ABSENT}


@pytest.mark.parametrize("make, words", [
    (lambda: types.SimpleNamespace(), "no get_provider()"),
    (lambda: types.SimpleNamespace(get_provider=lambda: (_ for _ in ()).throw(RuntimeError("x"))), "failed to start (RuntimeError)"),
    (lambda: types.SimpleNamespace(get_provider=lambda: object()), "does not match AiAlgoDesk's engine interface"),
    (lambda: types.SimpleNamespace(get_provider=lambda: type("Old", (Double,), {"interface": 99})()), "implements interface 99"),
])
def test_a_broken_engine_stays_off_with_its_reason(monkeypatch, make, words):
    module = types.ModuleType("atp_private.amw_a1")
    for k, v in vars(make()).items():
        setattr(module, k, v)
    _install(monkeypatch, module)
    assert loader.load() is None and words in loader.reason()


def test_a_good_engine_is_loaded_once_and_described(monkeypatch):
    module = types.ModuleType("atp_private.amw_a1")
    calls = []
    module.get_provider = lambda: calls.append(1) or Double()
    _install(monkeypatch, module)
    engine = loader.load()
    assert engine is not None and loader.load() is engine and calls == [1]
    assert loader.describe() == {"available": True, "name": "amw_a1", "version": "0.9.2", "timeframes": ["1h", "15m", "5m"]}
    result = engine.read(C.EngineRequest(symbol="NSE_INDEX:NIFTY50", as_of=datetime(2026, 12, 1, 10, 0, tzinfo=UTC), frames={},
                                         calendar=C.MarketCalendar(timezone="Asia/Kolkata", regular_open=time(9, 15), regular_close=time(15, 30))))
    assert result.signals == () and result.interface == C.INTERFACE_VERSION


def test_only_the_loader_names_the_private_package_and_nothing_touches_an_order_path():
    banned = ("app.execution", "app.paper", "app.trading", "app.live", "app.brokers", "app.deployments")
    for path in PACKAGE.glob("*.py"):
        text = path.read_text()
        assert "atp_private" not in text or path.name in ("loader.py", "__init__.py"), path.name
        tree = ast.parse(text)
        imported = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
        imported += [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
        assert not any(name.startswith(banned) for name in imported), path.name
