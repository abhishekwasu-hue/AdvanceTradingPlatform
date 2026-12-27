"""Owner 27 Dec: `atp.sh amw-read-now` (app/amw_vision/read_now.py) queues ONE FULL read for the owner through
copilot.queue_read (the same queue and daily cap as the Telegram "Re-read now" button) and prints its answer. Fakes only:
nothing reads a chart, calls a model or touches an order."""
import asyncio

from app.amw_vision import copilot, read_now
from app.db import session as db_session
from app.platform import live_owner


class _S:
    def __init__(self, user):
        self.user = user

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, model, key):
        return self.user


def _wire(monkeypatch, user, answer, seen):
    monkeypatch.setattr(db_session, "_session_factory", lambda: _S(user))
    monkeypatch.setattr(live_owner, "owner_user_id", lambda: 7)
    monkeypatch.setattr(live_owner, "is_owner", lambda u: u is not None and u == "owner")

    async def fake(session, u, symbol, now=None, trigger=copilot.TRIGGER):
        seen.append((u, symbol, trigger))
        return answer
    monkeypatch.setattr(copilot, "queue_read", fake)


def test_queues_one_full_read_for_the_owner_with_its_own_trigger(monkeypatch, capsys):
    seen = []
    _wire(monkeypatch, "owner", {"ok": True, "text": "FULL read queued"}, seen)
    assert asyncio.run(read_now.run()) == 0
    assert seen == [("owner", "NIFTY", read_now.TRIGGER)]
    assert "amw-read-now: FULL read queued" in capsys.readouterr().out


def test_a_refused_queue_is_exit_1_and_no_owner_is_exit_2(monkeypatch, capsys):
    seen = []
    _wire(monkeypatch, "owner", {"ok": False, "text": "Today's FULL reads are used up."}, seen)
    assert asyncio.run(read_now.run()) == 1
    assert "used up" in capsys.readouterr().out
    _wire(monkeypatch, None, {"ok": True, "text": "x"}, seen := [])
    assert asyncio.run(read_now.run()) == 2
    assert seen == []
