"""ADR-0028 decision 1 (owner approved 24 Dec): refresh-token reuse is caught at any depth by the token family id."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update

from app.auth import sessions as sess
from app.db.models import AuditLogRecord, NotificationRecord, User, UserSessionRecord
from tests.test_auth_api import _session_factory, client


def _run(coro):
    return asyncio.run(coro)


def _new_user(email: str) -> dict:
    body = client.post("/api/auth/register", json={"email": email, "password": "S3cur3Pass!"})
    assert body.status_code in (200, 201), body.text
    return body.json()


async def _rotate(token: str):
    async with _session_factory() as s:
        return await sess.rotate_refresh_token(s, token)


async def _row(session_id: int) -> UserSessionRecord:
    async with _session_factory() as s:
        return await s.get(UserSessionRecord, session_id)


async def _sid(token: str) -> int:
    async with _session_factory() as s:
        return await s.scalar(select(UserSessionRecord.id).where(UserSessionRecord.refresh_token_hash == sess.hash_refresh_token(token)))


async def _counts(user_email: str, session_id: int) -> tuple[int, int]:
    async with _session_factory() as s:
        uid = await s.scalar(select(User.id).where(User.email == user_email))
        audits = await s.scalar(select(func.count()).select_from(AuditLogRecord).where(
            AuditLogRecord.event == "refresh_token_reuse", AuditLogRecord.detail.like(f"session={session_id} %")))
        notes = await s.scalar(select(func.count()).select_from(NotificationRecord).where(
            NotificationRecord.user_id == uid, NotificationRecord.title == sess.REUSE_TITLE))
        return int(audits or 0), int(notes or 0)


async def _age(session_id: int, minutes: int = 5) -> None:
    async with _session_factory() as s:
        await s.execute(update(UserSessionRecord).where(UserSessionRecord.id == session_id)
                        .values(last_used_at=datetime.now(timezone.utc) - timedelta(minutes=minutes)))
        await s.commit()


def _me(access: str) -> int:
    return client.get("/api/auth/me", headers={"Authorization": f"Bearer {access}"}).status_code


def test_new_tokens_carry_a_hashed_family_id():
    body = _new_user("adr28-format@example.com")
    token = body["refresh_token"]
    family, secret = token.split(".")
    assert len(family) == 22 and len(secret) == 64
    row = _run(_row(_run(_sid(token))))
    assert row.token_family == sess.hash_family(family) and family not in row.token_family
    assert row.client_kind == "web"
    nxt = _run(_rotate(token))
    assert nxt is not None and nxt.refresh_token.split(".")[0] == family and nxt.refresh_token != token


def test_two_rotations_then_the_old_token_revokes_audits_and_notifies():
    body = _new_user("adr28-deep2@example.com")
    t0 = body["refresh_token"]
    sid = _run(_sid(t0))
    t1 = _run(_rotate(t0))
    _run(_age(sid))
    t2 = _run(_rotate(t1.refresh_token))
    _run(_age(sid))
    assert _run(_rotate(t0)) is None
    assert _run(_row(sid)).revoked_at is not None
    assert _run(_counts("adr28-deep2@example.com", sid)) == (1, 1)
    assert _run(_rotate(t2.refresh_token)) is None
    assert _me(t2.access_token) == 401


def test_a_deep_chain_still_catches_the_first_token():
    body = _new_user("adr28-deep@example.com")
    first = token = body["refresh_token"]
    sid = _run(_sid(first))

    async def chain(start: str) -> str:
        current = start
        async with _session_factory() as s:
            for _ in range(1100):
                issued = await sess.rotate_refresh_token(s, current)
                assert issued is not None
                current = issued.refresh_token
        return current
    last = _run(chain(token))
    _run(_age(sid))
    assert _run(_rotate(first)) is None
    assert _run(_row(sid)).revoked_at is not None
    assert _run(_counts("adr28-deep@example.com", sid)) == (1, 1)
    assert _run(_rotate(last)) is None


def test_grace_replay_retires_the_holder_web_gets_no_notification():
    body = _new_user("adr28-grace@example.com")
    t1 = body["refresh_token"]
    sid = _run(_sid(t1))
    t2 = _run(_rotate(t1))                       # the holder's rotation
    t3 = _run(_rotate(t1))                       # a replay inside the window: allowed once more (grace)
    assert t3 is not None
    assert _run(_row(sid)).grace_superseded_hash == sess.hash_refresh_token(t2.refresh_token)
    assert _run(_rotate(t2.refresh_token)) is None
    assert _run(_row(sid)).revoked_at is not None
    assert _run(_counts("adr28-grace@example.com", sid)) == (1, 0)     # audited, no notification for a web session
    assert _me(t3.access_token) == 401


def test_grace_replay_on_a_native_session_notifies():
    body = _new_user("adr28-native@example.com")
    t1 = body["refresh_token"]
    sid = _run(_sid(t1))

    async def native():
        async with _session_factory() as s:
            await s.execute(update(UserSessionRecord).where(UserSessionRecord.id == sid).values(client_kind="native"))
            await s.commit()
    _run(native())

    async def on(_tenant: int) -> bool:
        return True

    async def app_rotate(token: str):
        async with _session_factory() as s:
            return await sess.rotate_refresh_token(s, token, channel=sess.NATIVE, native_enabled=on)
    t2 = _run(app_rotate(t1))
    assert _run(app_rotate(t1)) is not None
    assert _run(app_rotate(t2.refresh_token)) is None
    assert _run(_counts("adr28-native@example.com", sid)) == (1, 1)


def test_a_lost_answer_retry_inside_the_window_revokes_nothing():
    body = _new_user("adr28-retry@example.com")
    t1 = body["refresh_token"]
    sid = _run(_sid(t1))
    assert _run(_rotate(t1)) is not None          # the answer was lost on the way
    retry = _run(_rotate(t1))                     # the client retries the same token at once
    assert retry is not None and _run(_row(sid)).revoked_at is None
    assert _run(_rotate(retry.refresh_token)) is not None
    assert _run(_counts("adr28-retry@example.com", sid)) == (0, 0)


def test_two_tabs_at_once_both_succeed_and_overwrite_the_grace_column():
    body = _new_user("adr28-tabs@example.com")
    t1 = body["refresh_token"]
    sid = _run(_sid(t1))
    a = _run(_rotate(t1))
    b = _run(_rotate(t1))
    c = _run(_rotate(t1))                         # a third racer: the column is overwritten, never inserted
    assert a and b and c
    assert _run(_row(sid)).grace_superseded_hash == sess.hash_refresh_token(b.refresh_token)


def test_old_format_rotates_into_the_new_format():
    body = _new_user("adr28-old@example.com")
    sid = _run(_sid(body["refresh_token"]))
    old = "A" * 64

    async def make_old():
        async with _session_factory() as s:
            await s.execute(update(UserSessionRecord).where(UserSessionRecord.id == sid).values(
                refresh_token_hash=sess.hash_refresh_token(old), token_family=None))
            await s.commit()
    _run(make_old())
    issued = _run(_rotate(old))
    assert issued is not None and "." in issued.refresh_token
    assert _run(_row(sid)).token_family == sess.hash_family(issued.refresh_token.split(".")[0])
    assert _run(_rotate(issued.refresh_token)) is not None


def test_unknown_family_and_bad_formats_revoke_nothing():
    body = _new_user("adr28-unknown@example.com")
    sid = _run(_sid(body["refresh_token"]))
    assert _run(_rotate("B" * 22 + "." + "C" * 64)) is None
    for bad in ("garbage", "x.y", "A" * 22 + "." + "B" * 63, "A" * 65, "", "A" * 22 + ".." + "B" * 63):
        assert _run(_rotate(bad)) is None
    assert _run(_row(sid)).revoked_at is None
    assert client.post("/api/auth/refresh", json={"refresh_token": "A" * 200}).status_code in (401, 422)   # the length cap


def test_a_made_up_secret_under_a_real_family_revokes_that_session():
    body = _new_user("adr28-madeup@example.com")
    family = body["refresh_token"].split(".")[0]
    sid = _run(_sid(body["refresh_token"]))
    assert _run(_rotate(f"{family}.{'Z' * 64}")) is None
    assert _run(_row(sid)).revoked_at is not None


def test_no_token_in_logs_audit_or_notifications(caplog):
    caplog.set_level(logging.DEBUG)
    body = _new_user("adr28-logs@example.com")
    t1 = body["refresh_token"]
    sid = _run(_sid(t1))
    t2 = _run(_rotate(t1))
    _run(_age(sid))
    assert _run(_rotate(t1)) is None
    secrets_seen = [t1, t2.refresh_token, t1.split(".")[0], t1.split(".")[1]]

    async def texts() -> str:
        async with _session_factory() as s:
            audit = (await s.scalars(select(AuditLogRecord.detail).where(AuditLogRecord.event == "refresh_token_reuse"))).all()
            notes = (await s.scalars(select(NotificationRecord.message).where(NotificationRecord.title == sess.REUSE_TITLE))).all()
            return " ".join([*audit, *notes])
    stored = _run(texts())
    for value in secrets_seen:
        assert value not in caplog.text and value not in stored


def test_http_refresh_still_works_and_reuse_over_http_is_401():
    body = _new_user("adr28-http@example.com")
    first = body["refresh_token"]
    r1 = client.post("/api/auth/refresh", json={"refresh_token": first})
    assert r1.status_code == 200 and "." in r1.json()["refresh_token"]
    sid = _run(_sid(r1.json()["refresh_token"]))
    _run(_age(sid))
    assert client.post("/api/auth/refresh", json={"refresh_token": first}).status_code == 401
    assert _me(r1.json()["access_token"]) == 401
