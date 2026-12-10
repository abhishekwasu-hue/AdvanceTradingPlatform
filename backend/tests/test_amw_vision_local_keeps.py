"""Owner 10 Dec (DECISIONS "LOCAL read keeps the plan"): a LOCAL read updates the same plan - its id, the events already sent
and the approval stay (the approval is asked again only when the trade side changed); the read gets the stored chart layer as
the earlier marking. Made-up data."""
from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace as NS

from app.amw_vision import live as L
from app.amw_vision import live_store as S
from tests.test_amw_vision_addendum7 import BRK, OLD_LAYER
from tests.test_amw_vision_live import _clean, _run, _runner, fake_private  # noqa: F401
from tests.test_auth_api import _session_factory

BUY = {"invalidation": 90.0, "areas": [{"plan": 0, "side": "buy", "low": 100.0, "high": 110.0}], "zones": [], "lines": []}
SELL = {"areas": [{"plan": 0, "side": "sell", "low": 130.0, "high": 140.0}]}


def test_side_changed_only_when_both_sides_are_known_and_differ():
    assert S.side_changed(BUY, SELL) and not S.side_changed(BUY, BUY)
    assert not S.side_changed(BUY, {"areas": []}) and not S.side_changed({}, SELL)


def _local(monkeypatch, new_levels):
    seen = []
    P = fake_private()

    def read(inst, candles, as_of, *, mode="FULL", plan=None, plan_status=None, break_event=None, effort=None,
             previous_layer=None, **kw):
        seen.append({"mode": mode, "previous_layer": previous_layer, "status": plan_status})
        return {"ok": True, "json": {"q": {"plans": []}, "decision": {"action": "WAIT"}}, "calls": 1, "cost_usd": 0.5,
                "seconds": 60.0, "charts": [], "changes": ["REZ moved"], "layer": {"5m": {"bars": [], "waves": ["kept + new"]}}}
    P.run.read = read
    P.live = NS(plan_levels=lambda obj: dict(new_levels), full_needed=lambda obj: None)
    _runner(monkeypatch, P)

    async def go():
        now = datetime.now(UTC)
        async with _session_factory() as s:
            old = await S.save_plan(s, obj={"old": True}, mode="FULL", levels=BUY, ref_close=125.0, now=now)
            await S.approve(s, old["id"], now)
            await S.mark_fired(s, old["id"], "a")
            await S.save_layer(s, old["id"], OLD_LAYER, now)
            await S.enqueue(s, S.LOCAL, trigger="BREAK confirmed - re-reading", event="z", plan_id=old["id"], now=now, brk=BRK)
            await s.commit()
        await L.drain(_session_factory)
        async with _session_factory() as s:
            return old, await S.current_plan(s), await S.layer_of(s, old["id"])
    return P, seen, *_run(go())


def test_a_local_read_keeps_the_plan_its_approval_and_sent_events(monkeypatch):
    P, seen, old, cur, layer = _local(monkeypatch, {"areas": BUY["areas"]})
    (r,) = seen
    assert r["mode"] == "LOCAL" and r["previous_layer"] == OLD_LAYER and r["status"] == S.APPROVED
    assert cur["id"] == old["id"] and cur["approved"] and cur["status"] == S.APPROVED and "a" in cur["fired"]
    assert layer["tfs"]["1d"] == OLD_LAYER["1d"] and layer["tfs"]["5m"]["waves"] == ["kept + new"]
    (name, _, kw) = next(c for c in P.tg.calls if c[0] == "send_read")
    assert kw["plan_status"] == S.APPROVED
    assert [b["text"] for b in kw["keyboard"]["inline_keyboard"][0]] == [L.BUTTONS[k] for k in ("details", "correct")]


def test_a_changed_trade_side_asks_for_approval_again(monkeypatch):
    P, seen, old, cur, layer = _local(monkeypatch, SELL)
    assert cur["id"] == old["id"] and not cur["approved"] and cur["status"] == S.NOT_REVIEWED and "a" in cur["fired"]
    (name, _, kw) = next(c for c in P.tg.calls if c[0] == "send_read")
    assert kw["plan_status"] == S.NOT_REVIEWED
    assert [b["text"] for b in kw["keyboard"]["inline_keyboard"][0]] == [L.BUTTONS[k] for k in ("details", "approve", "correct")]
