"""Owner 27 Dec ("give the VPS code to test Telegram; send all the chats on Telegram now"): `atp.sh amw-read-now`.

Queues ONE FULL AMW A1 read for the owner on the same queue as the Telegram "Re-read now" button and the Copilot Read
button (`copilot.queue_read`: owner account only, NIFTY, flag `amw_vision`, the daily cap kept). The worker runs it and
sends the full report (note + charts of every timeframe) to the owner's Telegram as always. Nothing here reads a chart,
calls a model, or places, blocks or changes an order. Prints the queue's answer in one line.
"""
from __future__ import annotations

import asyncio
import sys

TRIGGER = "owner ran atp.sh amw-read-now"


async def run() -> int:
    from app.amw_vision.copilot import queue_read
    from app.amw_vision.live import INSTRUMENT
    from app.db.models import User
    from app.db.session import _session_factory
    from app.platform import live_owner
    async with _session_factory() as session:
        user = await session.get(User, live_owner.owner_user_id())
        if user is None or not live_owner.is_owner(user):
            print("amw-read-now: the owner account is not configured", file=sys.stderr)
            return 2
        got = await queue_read(session, user, INSTRUMENT, trigger=TRIGGER)
    print(f"amw-read-now: {got['text']}")
    return 0 if got["ok"] else 1


def main() -> int:
    try:
        return asyncio.run(run())
    except Exception as exc:  # noqa: BLE001 - one line for the owner; details in the container log
        print(f"amw-read-now failed: {exc.__class__.__name__}: {str(exc)[:200]}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
