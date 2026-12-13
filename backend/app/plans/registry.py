"""The plan catalogue. Plans live in code, not the DB: their limits change with releases and
need review like any other business rule, and there are three of them. `tenants.plan` holds the
id; a SUPER_ADMIN changes it (Phase B3). An unknown id falls back to `free` so a typo in the DB
can only ever *restrict* a tenant, never unlock live trading by accident.
"""
import math
import os
from dataclasses import dataclass
from typing import Dict


@dataclass(frozen=True)
class Plan:
    id: str
    name: str
    max_active_deployments: int      # ACTIVE + PAUSED (STOPPED ones don't count)
    live_trading: bool               # may create/resume LIVE deployments and the worker will fire them; M55 S1 (owner
                                     # order): no plan grants it - LIVE is switched on only by the owner
    max_custom_strategies: int
    max_members: int                 # active users + open invites
    max_alert_channels: int
    description: str
    # Phase K (master prompt V3.14 rule 5): the commercial fields of the tier.
    price_monthly: float = 0.0        # in `currency`, per billing cycle MONTHLY
    price_yearly: float = 0.0
    currency: str = "INR"
    max_live_strategies: int = 0      # LIVE deployments at once (subset of max_active_deployments)
    max_backtests_per_month: int = 50
    max_api_calls_per_day: int = 0    # public API (0 = no public API access)
    max_accounts: int = 1             # broker accounts
    max_brokers: int = 1
    option_features: bool = False     # multi-leg structures, strike filters
    ai_features: bool = False         # conversational strategy builder, AI analytics
    marketplace_access: bool = False  # subscribe to / publish marketplace strategies
    support_level: str = "community"
    trial_days: int = 0
    # P0.8-C: monthly spend on external AI providers (INR) before the tenant falls back to the rule-based provider;
    # 0 = no cap. The operator sets `AI_BUDGET_INR_PRO` / `AI_BUDGET_INR_BUSINESS` to change the defaults.
    ai_monthly_budget_inr: float = 0.0
    # AMW-1 (docs/design/AMW_PORT.md §4.1): limits for the features the AMW port adds. Enforced only while the
    # `plan_limits_v2` flag is on (app/plans/limits.py); each later slice reads its own field. The defaults are the
    # Free values, so a plan that forgets a field is restricted, never unlocked. Personal resources (watchlists,
    # reports, report schedules, Lab strategies, Lab CPU) are counted per user, like every personal row (BT1b).
    # Provisional values (open question AMW1-1 in docs/OPEN_QUESTIONS.md): AMW's free / pro / premium tiers mapped onto Free / Pro / Business.
    max_watchlists: int = 5                # named watchlists per user (AMW-2)
    max_screen_symbols: int = 50           # symbols in one screener run
    reports_per_day: int = 10              # reports generated per user per day (AMW-14)
    report_retention_days: int = 7         # stored reports are deleted after this many days (AMW-14)
    report_storage_mb: int = 50            # stored report bytes per user (AMW-14)
    report_schedules: int = 1              # report schedules per user (AMW-15)
    min_schedule_interval_min: int = 60    # shortest interval a schedule may repeat at (AMW-15)
    lab_strategies: int = 3                # Strategy Lab strategies per user (AMW-19)
    lab_cpu_seconds_per_day: int = 300     # sandbox CPU seconds per user per day (AMW-21)
    # Route 3 (BIZ-1 B6): Pro may pair the user's own runner (Route 1, docs/design/USER_RUNNER.md). Runner S4c reads it:
    # AiAlgoDesk's signed state carries it (`plan_runner`); False pauses the runner's new entries, exits continue. False on
    # every other plan (restricted by default).
    runner: bool = False


def _budget(name: str, default: float) -> float:
    try:
        return max(0.0, float(os.environ.get(name, str(default))))
    except ValueError:
        return default


PLANS: Dict[str, Plan] = {
    "free": Plan(
        id="free", name="Basic",   # BIZ-1 B6 (BIZ1-Q2 default): shown as "Basic"; the id `free` is unchanged (no data change)
        max_active_deployments=2, live_trading=False, max_custom_strategies=3,
        max_members=1, max_alert_channels=1,
        description="Paper trading only. Try strategies on live market data with one account.",
        max_backtests_per_month=50, max_accounts=1, max_brokers=1, support_level="community",
        max_watchlists=5, max_screen_symbols=50, reports_per_day=10, report_retention_days=7, report_storage_mb=50,
        report_schedules=1, min_schedule_interval_min=60, lab_strategies=3, lab_cpu_seconds_per_day=300,
    ),
    "pro": Plan(
        id="pro", name="Pro", max_active_deployments=10, live_trading=False, max_custom_strategies=25,
        max_members=5, max_alert_channels=5,
        description="For a small desk: up to 10 concurrent deployments and 5 team members.",
        price_monthly=2999.0, price_yearly=29990.0, max_live_strategies=5, max_backtests_per_month=500,
        max_api_calls_per_day=5000, max_accounts=3, max_brokers=2, option_features=True, ai_features=True,
        marketplace_access=True, support_level="email", trial_days=14, ai_monthly_budget_inr=_budget("AI_BUDGET_INR_PRO", 1500.0),
        max_watchlists=25, max_screen_symbols=500, reports_per_day=200, report_retention_days=90, report_storage_mb=1000,
        report_schedules=10, min_schedule_interval_min=15, lab_strategies=50, lab_cpu_seconds_per_day=3600, runner=True,
    ),
    "business": Plan(
        id="business", name="Business", max_active_deployments=50, live_trading=False, max_custom_strategies=200,
        max_members=25, max_alert_channels=5,
        description="For prop desks and advisories: 50 concurrent deployments, 25 members, priority support.",
        price_monthly=14999.0, price_yearly=149990.0, max_live_strategies=50, max_backtests_per_month=5000,
        max_api_calls_per_day=100000, max_accounts=20, max_brokers=5, option_features=True, ai_features=True,
        marketplace_access=True, support_level="priority", trial_days=14, ai_monthly_budget_inr=_budget("AI_BUDGET_INR_BUSINESS", 10000.0),
        max_watchlists=100, max_screen_symbols=2500, reports_per_day=1000, report_retention_days=365, report_storage_mb=5000,
        report_schedules=50, min_schedule_interval_min=5, lab_strategies=200, lab_cpu_seconds_per_day=18000,
    ),
}

DEFAULT_PLAN_ID = "free"


def platform_ai_budget_inr(plan_id: str) -> float | None:
    """M72 PR-1b (M72Q-1): the operator's monthly budget in rupees for the PLATFORM AI key (app/ai/platform_key.py) on one
    plan, from `AI_PLATFORM_BUDGET_INR_<PLAN>` on the host. No number lives in code: unset, empty or not a number = Not set
    (None), and a plan with no budget set never reaches the platform key (the Free plan included). The owner's value in
    Admin (platform control `ai_platform_limits`) comes before this one."""
    raw = os.environ.get(f"AI_PLATFORM_BUDGET_INR_{(plan_id or '').upper()}", "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if math.isfinite(value) and value >= 0 else None


def get_plan(plan_id: str) -> Plan:
    return PLANS.get((plan_id or "").lower(), PLANS[DEFAULT_PLAN_ID])
