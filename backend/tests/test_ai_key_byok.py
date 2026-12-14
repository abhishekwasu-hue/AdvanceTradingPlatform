"""Owner decision AI-KEY: the platform AI key is never available to users; every user uses their own AI key.

- A new organisation never gets the platform key - not even with `ai_platform_key` ON for everyone or allow-listed; only
  the owner's organisation (the platform owner account's) does.
- The Basic plan with the user's own key: every AI feature takes the user-key path (the plan's AI gate does not apply).
- No key: the plain "Connect your own AI key" answer with the Settings › AI link - never a silent rules answer.
Every key here is an obviously fake string and every provider a mocked transport: no test reaches a real provider.
"""
import pytest
from fastapi import HTTPException

from app.ai import platform_key, resolve
from app.ai.providers import RuleBasedProvider
from app.db.models import Tenant, User
from app.platform import controls, phase0_lock
from tests.test_auth_api import _session_factory, client
from tests.test_m72_pr1b_platform_key import _consent, _resolve, _set_limits
from tests.test_settings_a_connect_ai import A_KEY, Mocks, _connect, _flags, _run, _user

REAL_IS_OWNER_ORG = platform_key.is_owner_org


@pytest.fixture
def one_key():
    _flags(ui_v2=True, ai_one_key=True)
    yield
    _flags(ui_v2=False, ai_one_key=False, vision_byok=False)


@pytest.fixture
def platform(monkeypatch):
    """`ai_platform_key` ON for everyone, a platform key on the host, every provider on a mocked transport - and the REAL
    owner's-organisation rule (the M72 tests stand their users in for the owner's organisation; these do not)."""
    from tests import test_m72_pr1b_platform_key as m72
    gen = m72.platform.__wrapped__(monkeypatch) if hasattr(m72.platform, "__wrapped__") else None
    if gen is None:
        pytest.skip("the M72 platform fixture is not reachable")
    mocks = next(gen)
    monkeypatch.setattr(platform_key, "is_owner_org", REAL_IS_OWNER_ORG)
    yield mocks
    next(gen, None)
FEATURE_TASKS = {"Ask AI / copilot": ("copilot", False), "strategist": ("strategist", False),
                 "option-chain Ask AI": ("option_chain_ask", False), "Analyze a chart": ("chart_analyze", True)}


def _owner_is(monkeypatch, tenant_id):
    async def owner(session):
        return tenant_id
    monkeypatch.setattr(phase0_lock, "owner_tenant_id", owner)


async def _features(tenant_id):
    async with _session_factory() as session:
        return await controls.features_for_tenant(session, tenant_id)


# --- the platform key: the owner's organisation only ---------------------------------------------------------------------

def test_a_new_organisation_never_gets_the_platform_key_even_with_the_flag_on_for_everyone(platform, monkeypatch):
    _, owner = _user("aikey-owner@example.com")
    _, me = _user("aikey-new@example.com", plan="free")
    _owner_is(monkeypatch, owner["tenant_id"])
    _run(_consent(me))
    _run(_set_limits({p: 1000.0 for p in ("free", "pro")}, 50.0))
    provider = _run(_resolve(me))
    assert type(provider) is RuleBasedProvider and not platform.calls       # never the platform key
    assert _run(_features(me["tenant_id"]))["ai_platform_key"] is False
    assert _run(_features(owner["tenant_id"]))["ai_platform_key"] is True
    assert client.get("/api/ai/platform/usage", headers=_user("aikey-new2@example.com")[0]).status_code == 404


def test_an_allow_listed_organisation_that_is_not_the_owners_does_not_get_it_either(platform, monkeypatch):
    _, me = _user("aikey-listed@example.com", plan="free")
    _owner_is(monkeypatch, None)                                              # no owner resolved: nobody gets it
    _run(_consent(me))
    _run(_set_limits({p: 1000.0 for p in ("free", "pro")}, 50.0))

    async def allow_list():
        async with _session_factory() as session:
            current = await controls._get(session, controls.KEY_FEATURE_FLAGS)
            flags = dict(current.get("flags") or {})
            flags["ai_platform_key"] = {"on": False, "tenants": [me["tenant_id"]]}
            await controls._set(session, controls.KEY_FEATURE_FLAGS, {"flags": flags}, None)
            await session.commit()
    _run(allow_list())
    assert type(_run(_resolve(me))) is RuleBasedProvider and not platform.calls


def test_the_owners_organisation_with_the_flag_still_answers_on_the_platform_key(platform, monkeypatch):
    _, me = _user("aikey-ownerorg@example.com")
    _owner_is(monkeypatch, me["tenant_id"])
    _run(_consent(me))
    _run(_set_limits({"pro": 1000.0}, 50.0))
    provider = _run(_resolve(me))
    assert isinstance(provider, platform_key.PlatformKeyProvider)


def test_the_flag_stays_off_by_default_and_out_of_every_default_on_list():
    from app.platform import deployment_phase
    from app.platform.trader_pack import PACK
    assert "ai_platform_key" in controls.DEFAULT_OFF_FLAGS and "ai_platform_key" not in controls.DEFAULT_ON_FLAGS
    assert "ai_platform_key" not in PACK and "ai_platform_key" not in deployment_phase.SEED


# --- Basic + the user's own key: every feature on the user-key path --------------------------------------------------------

def test_basic_plan_with_an_own_key_every_feature_takes_the_user_key_path(one_key, monkeypatch):
    Mocks().install(monkeypatch)
    headers, me = _user("aikey-basic-own@example.com", plan="free")
    assert _connect(headers, A_KEY, consent=True).json()["ok"] is True

    async def go():
        async with _session_factory() as session:
            user = await session.get(User, me["id"])
            tenant = await session.get(Tenant, me["tenant_id"])
            out = {name: await resolve.provider_for_user(session, user, tenant, task, need_vision=vision)
                   for name, (task, vision) in FEATURE_TASKS.items()}
            from app.chart_reader import service as reader  # Chart reader and My method: the user's own Claude key
            out["Chart reader / My method"] = await reader.own_key(session, user)
            return out
    got = _run(go())
    for name in FEATURE_TASKS:
        assert resolve.is_user_key(got[name]), name
    assert got["Chart reader / My method"] == A_KEY


# --- no key: the plain answer, never a silent rules answer ---------------------------------------------------------------

def test_no_key_gives_the_connect_your_own_ai_key_answer(one_key, monkeypatch):
    Mocks().install(monkeypatch)
    _, me = _user("aikey-basic-none@example.com", plan="free")

    async def go():
        async with _session_factory() as session:
            user = await session.get(User, me["id"])
            tenant = await session.get(Tenant, me["tenant_id"])
            return {name: await resolve.provider_for_user(session, user, tenant, task, need_vision=vision)
                    for name, (task, vision) in FEATURE_TASKS.items()}
    got = _run(go())
    for name, provider in got.items():
        assert isinstance(provider, RuleBasedProvider), name
        assert resolve.no_key_note(provider) == {"code": "ai_not_connected", "message": resolve.NOT_CONNECTED_MESSAGE,
                                                 "settings": "/settings/ai"}
        with pytest.raises(HTTPException) as info:
            async def refuse(p=provider):
                async with _session_factory() as session:
                    await resolve.refuse_if_not_connected(session, me["tenant_id"], p)
            _run(refuse())
        assert info.value.status_code == 409 and info.value.detail["code"] == "ai_not_connected"
    assert resolve.NOT_CONNECTED_MESSAGE.startswith("Connect your own AI key")


def test_no_key_on_the_chart_reader_says_connect_your_own_ai_key_with_the_link():
    from app.chart_reader import service as reader
    assert reader.NOT_CONNECTED.startswith("Connect your own AI key") and reader.SETTINGS_AI_PATH == "/settings/ai"


def test_the_strategist_without_a_key_says_so_and_with_a_key_does_not(one_key, monkeypatch):
    from tests.test_phase_aw_strategist import _bars, _sessions
    Mocks().install(monkeypatch)
    headers, _me = _user("aikey-strategist@example.com", plan="free")
    candles = _bars(_sessions(days=10, minutes=1))
    body = client.post("/api/ai/strategist/build", headers=headers, json={"symbol": "NIFTY 50", "candles": candles}).json()
    assert body["provider"] == "rule_based" and body["ai_key"]["code"] == "ai_not_connected"
    assert body["ai_key"]["message"].startswith("Connect your own AI key") and body["ai_key"]["settings"] == "/settings/ai"
    assert _connect(headers, A_KEY, consent=True).json()["ok"] is True
    body = client.post("/api/ai/strategist/build", headers=headers, json={"symbol": "NIFTY 50", "candles": candles}).json()
    assert body["provider"] == "anthropic" and body["ai_key"] is None


# --- owner decisions AI-KEY-Q1..Q3 -----------------------------------------------------------------------------------------

def test_q1_ai_one_key_is_on_by_default_for_a_new_organisation():
    assert "ai_one_key" in controls.DEFAULT_ON_FLAGS

    async def go():
        async with _session_factory() as session:
            current = await controls._get(session, controls.KEY_FEATURE_FLAGS)
            flags = dict(current.get("flags") or {})
            flags.pop("ai_one_key", None)                                    # no stored entry: the code default
            await controls._set(session, controls.KEY_FEATURE_FLAGS, {"flags": flags}, None)
            await session.commit()
            return await controls.features_for_tenant(session, 987654)       # an organisation nobody listed
    assert _run(go())["ai_one_key"] is True


def test_q2_a_strategy_draft_without_a_key_is_labelled_made_by_rules(one_key):
    from tests.test_phase_l_ai import _owner
    headers, _ = _owner("aikey-draft-rules@example.com")
    draft = client.post("/api/ai/drafts", headers=headers, json={"prompt": "Go long when RSI(14) crosses above 30 on 5min"})
    assert draft.status_code == 201, draft.text
    body = draft.json()
    assert body["provider"] == "rule_based" and body["status"] == "DRAFT"                    # the draft is kept
    assert body["ai_key"] == {"code": "ai_not_connected", "message": "Made by rules, without AI - connect your own AI key",
                              "settings": "/settings/ai"}
    listed = client.get("/api/ai/drafts", headers=headers).json()
    assert listed[0]["ai_key"]["message"].startswith("Made by rules, without AI")


def test_q3_the_copilot_no_key_line_is_only_the_new_message(one_key):
    from app.ai import copilot_chat as chat
    assert chat.NO_KEY_TITLE == "Connect your own AI key"
    headers, _me = _user("aikey-copilot-line@example.com", plan="free")
    ai = client.get("/api/ai/chat/home", headers=headers).json()["ai"]
    assert ai["ready"] is False and ai["title"] == "Connect your own AI key"
    assert "answers are from rules" not in ai["title"] and "AI is off" not in ai["title"]
