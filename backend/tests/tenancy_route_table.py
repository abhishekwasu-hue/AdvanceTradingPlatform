"""Z10-c (G6): every `/api/*` route and who may call it. tests/test_z10c_tenancy_sweep.py fails when a route exists
that this table does not classify (or the table lists a route that no longer exists), so every new route - including
the ones open PRs add - is classified when it merges, and the sweep then tests it like the others.

Classes (the sweep checks each against the route's dependencies and with real requests):
- "public: <why>"  no login (catalogues, health probes, sign-in flows, webhooks with a secret token);
- "key"            the public REST API: an API key, never a login token;
- "admin"          SUPER_ADMIN only (a tenant OWNER gets 403);
- "owner"          the organisation's OWNER (team:manage); a plain member and a VIEWER get 403;
- "trader"         a write that needs a trading role and scope; a VIEWER and a member denied every scope get 403;
- "member"         a read by any logged-in member of the organisation; "member: <why>" names a read that returns only the
                   caller's own rows (never another member's, BT1b);
- "self: <why>"    a write any member may make, because it touches only the caller's own data or computes and stores
                   nothing (a VIEWER may do it).
Every route except "public" refuses an anonymous request, and none lets another organisation read or change this
organisation's rows. To classify a new route: pick the class its dependencies give it (the sweep prints the
suggestion) and, for "public" / "self", say why.
"""
from typing import Dict, Tuple

# Why a route needs no login (public) or may be called by any member (self).
P_SIGN_IN = ("public: sign-up, login, token refresh, password reset, invites and e-mail verification - the token in the path or "
             "body is the credential (rate limited)")
P_GOOGLE_SIGN_IN = ("public: Google sign-in (GS-1) - the signed state cookie and Google's verified ID token are the credential "
                    "(rate limited; 404 until both credentials are set)")
P_SIGN_IN_PROVIDERS = ("public: which sign-in provider buttons the sign-in page shows (booleans, the live providers' names, the "
                       "ui_v2 layout switch; no data)")
P_SOCIAL_SIGN_IN = ("public: sign-in providers (M73: Google, Facebook) - the signed per-provider state cookie and the provider's "
                    "own exchange are the credential (rate limited as /login; 404 until the credentials are set)")
P_BROKER_SIGN_IN = ("public: \"Continue with your broker\" (M74, broker:<id> providers) - the signed per-provider state cookie and "
                    "the broker's own code exchange with AiAlgoDesk's platform app are the credential (rate limited as /login; 404 "
                    "until that broker's platform app is set and approved)")
P_SOCIAL_PENDING = ("public: a pending provider step (M73) - the signed, single-use step token in the body is the credential "
                    "(10 minutes; the mailed confirmation link 24 hours), and a link needs the account's own password and "
                    "two-factor code (rate limited and locked out as /login)")
S_OWN_SIGN_IN_WAYS = ("self: the caller's own linked sign-in providers (M73 Settings › Account): start a link for the caller's own "
                      "account, or unlink one (refused when it is the last way to sign in)")
P_INVITE_REQUEST = ("public: \"Request access\" (M95-Q3, sign-up access order) - an e-mail, an optional name and note stored "
                    "for the admin, in the Closed and Code modes; per-IP limited (+ CAPTCHA when set up); the same 202 for "
                    "every accepted call; no data returned")
S_OWN_VISION = ("self: the caller's own ✅ / ❌ on, or Use / Remove of the lesson of, one of the caller's own AI readings of a bot "
                "chart (BOT-VISION V5); never an order")
P_PAYMENT_WEBHOOK = "public: payment provider webhook, verified by its signature"
P_PLANS = "public: the plan catalogue"
P_OAUTH_CALLBACK = "public: the broker's OAuth redirect; the signed state parameter names the organisation"
P_BROKER_CATALOGUE = "public: the broker catalogue"
S_PARSE_ONLY = "self: parses the strategy text in the request; stores nothing (signed in since M55 O2)"
P_FUNDAMENTALS = ("public: shared market reference data and computations over it; a logged-in caller also reads its own organisation's "
                  "contributed rows, never another organisation's (app/fundamentals/visibility.py)")
P_INSTRUMENTS = "public: the instrument catalogue"
P_NEWS_EVENTS = ("public: the shared news feed; a logged-in caller also reads its own organisation's manual entries, never "
                 "another organisation's (app/fundamentals/visibility.py)")
P_API_DOCS = "public: public API documentation"
P_API_SCOPES = "public: public API scope catalogue"
P_PWA = "public: PWA install/update counters only (rate limited)"
S_QUANT = "self: computes over the request body (and the organisation's own financials); stores nothing (signed in since M55 O2)"
P_STRATEGY_CATALOGUE = "public: the built-in strategy catalogue (a logged-in caller also sees its own custom strategies)"
S_STRATEGY_RUN = ("self: runs a strategy over the candles in the request for the caller (enrich also adds it to the caller's own "
                  "signal history); stores nothing shared (signed in since M55 O2)")
S_FUNDAMENTALS_MODEL = ("self: runs a valuation / score / screen model over the shared reference data and the caller's own "
                        "organisation's rows; stores nothing (signed in since M55 O2)")
# M55 O2: compute-only routes under a prefix the 'self' class otherwise never takes (test_z10c_tenancy_sweep.py): they
# write nothing shared and nothing on the order path, so a VIEWER may run them like any member.
SELF_COMPUTE_UNDER_GUARDED_PREFIX = frozenset({
    ("POST", "/api/strategies/v2/plot"),          # SFC P1: draws his own strategy; stores nothing, orders nothing
    ("POST", "/api/strategies/v2/check"),         # SFC P5: compiles the strategy in the request; stores nothing
    ("POST", "/api/strategies/{strategy_id}/chart-run"),
    ("POST", "/api/strategies/{strategy_id}/signal"),
    ("POST", "/api/strategies/{strategy_id}/signal/enrich"),
    ("POST", "/api/fundamentals/companies/{symbol}/analysis/dcf"),
    ("POST", "/api/fundamentals/companies/{symbol}/analysis/score"),
    ("POST", "/api/fundamentals/companies/{symbol}/analysis/sector-specific"),
    ("POST", "/api/fundamentals/companies/{symbol}/analysis/valuation"),
    ("POST", "/api/fundamentals/fusion"),
    ("POST", "/api/fundamentals/screener"),
})
P_HEALTH = "public: health and status probes for uptime monitors and the status page (aggregates only)"
P_TELEGRAM_WEBHOOK = "public: Telegram inbound webhook, authenticated by the secret token in the path"
P_TV_WEBHOOK = "public: TradingView webhook, authenticated by the secret token in the path"
P_UNSUBSCRIBE = "public: signed one-click unsubscribe link"
P_REGIMES = "public: the market regime catalogue"
P_LEGAL = "public: the Privacy notice, Terms of use and Risk disclosure - the sign-up form links them before an account exists"
P_SITE_PAGES = "public: the marketing pages of the front page (static product text; 404 while marketing_site is off)"
P_INTRO_VIDEO = "public: the front door's intro video link (one operator-set https address or null; M95 F4)"
P_GUEST_DEMO = ("public: the stored \"Look inside\" snapshot of one past market day (two indices, no prices, no per-user "
                "data; per-IP limited; 404 while guest_demo is off or nothing is stored)")
P_ONBOARDING_UNSUBSCRIBE = "public: the first-week e-mails' signed unsubscribe link (the token is the authority)"
S_OWN_REFERRAL = ("self: the caller's own invite code (created once) or his own account's one referral claim; the referrer is "
                  "never named to anyone")
P_STATUS_PAGE = "public: the public status page (component states and the incident banner only; rate limited)"
M_OWN_TAX = ("member: the caller's own closed trades only (tenant and user) - a member never sees another member's trades and "
             "the organisation owner sees only their own (BT1b; tests/test_tax_report_own.py)")
S_END_VIEW = ("self: ends the read-only support view behind the caller's own token (the one write a view token may make); a "
              "normal sign-in has no view to end")
M_OWN_SUPPORT_ACCESS = "member: the caller's own record of when AiAlgoDesk support viewed their account (their own rows only)"
M_OWN_CHAIN_HISTORY = ("member: TM 9.4 - the organisation's own recorded option chains only (tenant-private store, TM-7) and, within it, "
                       "only the rows read through the caller's own broker session (BT1b); another organisation reads nothing")
S_OWN_LEGAL = "self: records the caller's own acceptance of the legal documents' current versions"
S_SUPPORT = "self: the support bot answers how-to questions from the docs; no tools, reads no positions or orders (rate limited)"
S_OWN_ACCOUNT = "self: the caller's own account, sessions and two-factor settings"
S_OWN_AI_KEY = "self: the caller's own AI key, prefs and Vision reports (per user)"
S_OWN_AI_LANGUAGE = "self: the caller's own AI language preference"
S_OWN_PROFILE = "self: the caller's own trader profile"
S_OWN_STUDIES = ("self: M77 SX-2 - saves or deletes the caller's own study (tenant and user); the server reads every number "
                 "itself from the caller's own scope; no route names another user")
S_OWN_COPILOT_CHAT = "self: deletes the caller's own Copilot conversation (tenant and user); no route names another user"
S_OWN_ACK = "self: the caller's own Copilot terms acknowledgement"
S_OWN_INTERVIEW = "self: the caller's own strategy interview; nothing deploys"
S_COPILOT = "self: a Copilot read or research run for the caller: read-only tools, no order, no other member's data changes"
S_BACKTEST = "self: a backtest computed for the caller; stores nothing another member relies on"
S_BACKTEST_BARS = ("self: the bars a backtest runs on, read for the caller (the organisation's own broker session, else the shared "
                   "Daily history); stores nothing")
S_OWN_DRAWINGS = "self: the caller's own chart drawings (per user)"
S_OWN_LAYOUTS = "self: the caller's own saved chart workspace layouts (per user)"
S_OWN_WATCHLISTS = "self: the caller's own watchlists (tenant and user); another member's or organisation's list is a 404"
S_OWN_CHART_ANALYSES = ("self: the caller's own chart images and analyses (tenant and user); another member's or organisation's "
                        "item is a 404 (rate limited, plan limits)")
S_OWN_PREFS = "self: the caller's own UI preferences (tenant and user); no route names another user"
S_OWN_JOURNAL = "self: the caller's own journal settings and tags on their own trades"
S_OWN_JOURNAL_LAYER = ("self: the caller's own journal entries only (notes, own tags, checklist, images, manual outside-AiAlgoDesk "
                       "entries) - journal data; never an order, a position or a broker call")
S_READ_MARKS = "self: read marks are per user"
S_OWN_CHECKIN_READ = ("member: the caller's own check-in only (P2-8 J2, private: another member, an admin included, gets 404)")
S_OWN_TELEGRAM = "self: links or unlinks the caller's own Telegram chat"
S_FEEDBACK = "self: sends product feedback (rate limited)"
S_REPORT = ("self: Report a problem - the caller's own scrubbed message and a closed list of context fields into the feedback "
            "inbox; tenant and user from the session (rate limited)")
S_NEWS_CLASSIFY = "self: classifies the organisation's pending feed items with its own AI key (metered, like a Copilot question)"
S_OWN_VERDICTS = "self: the caller's own verdicts on feed items"
S_PREVIEW = "self: previews the contract a deployment would trade; stores nothing"
S_OWN_MARKET_DATA = ("self: reads candles / option chains / watchlist quotes through a broker session - the organisation's (its budget) or, with the "
                     "bring-your-own-broker tier on, the caller's own; nothing is stored; rate limited per user")
S_OWN_WHATIF = "self: models the caller's OWN open positions at the spot and IVs in the request; stores nothing, changes no order"
S_COMPUTE = "self: computes over the request body or the organisation's data and returns it; stores nothing"
S_OWN_EVIDENCE_TELEGRAM = ("self: sends the caller's OWN evidence image (a pack whose user is the caller) to the caller's own linked "
                           "private Telegram chat; stores nothing, never another member's pack or chat (rate limited)")


ROUTE_TABLE: Dict[Tuple[str, str], str] = {
    ("GET", "/api/accounts"): "member",
    ("GET", "/api/accounts/mine"): "member",
    ("GET", "/api/accounts/mine/paper"): "member",
    ("POST", "/api/accounts/mine/paper"): "trader",
    ("PATCH", "/api/accounts/mine/paper/{sub_id}"): "trader",
    ("POST", "/api/accounts/mine/paper/order"): "trader",
    ("POST", "/api/accounts/mine/paper/exit"): "trader",
    ("POST", "/api/accounts/mine/{account_id}/group"): "trader",
    ("POST", "/api/accounts/mine/{account_id}/role"): "trader",
    ("PATCH", "/api/accounts/{account_id}"): "trader",
    ("POST", "/api/accounts/{account_id}/default"): "trader",
    ("POST", "/api/accounts/{account_id}/disable"): "trader",
    ("POST", "/api/accounts/{account_id}/enable"): "trader",
    ("POST", "/api/accounts/{account_id}/sync"): "trader",
    ("GET", "/api/admin/alerts/dead-letters"): "admin",
    ("POST", "/api/admin/alerts/dead-letters/replay"): "admin",
    ("GET", "/api/admin/alerts/outbox"): "admin",
    ("GET", "/api/admin/audit-logs"): "admin",
    ("GET", "/api/admin/beta/cohort"): "admin",
    ("GET", "/api/admin/invite-requests"): "admin",
    ("PATCH", "/api/admin/invite-requests/{request_id}"): "admin",
    ("POST", "/api/admin/invite-requests/{request_id}/approve"): "admin",
    ("POST", "/api/admin/invite-requests/{request_id}/deny"): "admin",
    ("GET", "/api/admin/signup-access"): "admin",
    ("PUT", "/api/admin/signup-access"): "admin",
    ("POST", "/api/admin/signup-access/invitations/{invitation_id}/resend"): "admin",
    ("POST", "/api/admin/signup-access/invitations/{invitation_id}/revoke"): "admin",
    ("PUT", "/api/admin/beta/cohort/stage"): "admin",
    ("GET", "/api/admin/beta/feedback"): "admin",
    ("GET", "/api/admin/support/tickets"): "admin",
    ("PUT", "/api/admin/support/tickets/{ticket_id}"): "admin",
    ("GET", "/api/admin/support/settings"): "admin",
    ("PUT", "/api/admin/support/settings"): "admin",
    ("GET", "/api/admin/beta/invite-codes"): "admin",
    ("POST", "/api/admin/beta/invite-codes"): "admin",
    ("POST", "/api/admin/beta/invite-codes/{code_id}/revoke"): "admin",
    ("GET", "/api/admin/billing/{tenant_id}"): "admin",
    ("POST", "/api/admin/billing/{tenant_id}/payment"): "admin",
    ("GET", "/api/admin/chart-analyze/settings"): "admin",   # Analyze a chart: sizes, retention, plan limits, cost caps
    ("PUT", "/api/admin/chart-analyze/settings"): "admin",
    ("GET", "/api/admin/chart-reader/settings"): "admin",   # M86 W1: the chart reader: model, effort, key names, timeframes, pair, prices
    ("PUT", "/api/admin/chart-reader/settings"): "admin",
    # MO3 (a): the admin console's read-only sections (app/admin/console.py).
    ("GET", "/api/admin/console/ai-cost"): "admin",
    ("GET", "/api/admin/console/diagnostics"): "admin",
    ("GET", "/api/admin/console/support/users/{user_id}"): "admin",
    ("GET", "/api/admin/console/system"): "admin",
    ("GET", "/api/admin/console/users"): "admin",
    ("GET", "/api/admin/console/activation"): "admin",
    # MO3-A1: the admin's read-only "View as user" (app/admin/view_as_routes.py).
    ("GET", "/api/admin/view-sessions"): "admin",
    ("POST", "/api/admin/view-sessions"): "admin",
    ("GET", "/api/admin/view-sessions/{view_id}"): "admin",
    ("POST", "/api/admin/view-sessions/{view_id}/end"): "admin",
    ("POST", "/api/ui/ticket-metrics"): "self: M76 MP-0 one order ticket's report - closed labels and counts into /metrics, nothing stored (rate limited)",
    ("GET", "/api/view-session"): "member",
    ("POST", "/api/view-session/end"): S_END_VIEW,
    ("GET", "/api/me/support-access"): M_OWN_SUPPORT_ACCESS,
    # A2: Admin > System > Alerts (app/observability/ops_routes.py) - platform-wide, SUPER_ADMIN + two-factor.
    ("GET", "/api/admin/ops-alerts"): "admin",
    ("POST", "/api/admin/ops-alerts/run"): "admin",
    ("POST", "/api/admin/ops-alerts/test"): "admin",
    ("POST", "/api/admin/ops-alerts/telegram"): "admin",
    ("DELETE", "/api/admin/ops-alerts/telegram"): "admin",
    ("GET", "/api/admin/controls"): "admin",
    ("PUT", "/api/admin/controls/brokers"): "admin",
    ("GET", "/api/admin/controls/flags"): "admin",
    ("PUT", "/api/admin/controls/flags/{name}"): "admin",
    ("PUT", "/api/admin/controls/live-orgs/{tenant_id}"): "admin",          # M55 S1b: the owner's LIVE grant
    ("GET", "/api/admin/controls/srv2-agent-mode"): "admin",              # SRV2 P3: the owner's agent mode
    ("PUT", "/api/admin/controls/srv2-agent-mode"): "admin",
    ("GET", "/api/admin/controls/srv2-settings/{symbol}"): "admin",     # SRV2 P2: the owner's bot settings
    ("PUT", "/api/admin/controls/srv2-settings/{symbol}"): "admin",
    ("PUT", "/api/admin/controls/srv2-signal-symbols"): "admin",
    ("GET", "/api/admin/controls/srv2-positions"): "admin",              # SRV2 P4: the bot's positions, read-only
    ("GET", "/api/admin/controls/srv2-status"): "admin",                 # owner 25 Nov: the bot's one-line status on his Terminal
    ("PUT", "/api/admin/controls/maintenance"): "admin",
    ("GET", "/api/admin/controls/marketplace-terms"): "admin",
    ("PUT", "/api/admin/controls/marketplace-terms"): "admin",
    ("GET", "/api/admin/controls/ai-platform"): "admin",
    ("PUT", "/api/admin/controls/ai-platform"): "admin",
    ("GET", "/api/admin/controls/copilot-agent-limits"): "admin",
    ("PUT", "/api/admin/controls/copilot-agent-limits"): "admin",
    ("GET", "/api/admin/controls/risk-ceilings"): "admin",
    ("PUT", "/api/admin/controls/risk-ceilings"): "admin",
    ("GET", "/api/admin/controls/trader-pack"): "admin",
    ("POST", "/api/admin/controls/trader-pack"): "admin",
    ("POST", "/api/admin/controls/trader-pack/undo"): "admin",
    ("GET", "/api/admin/deployments"): "admin",
    ("GET", "/api/admin/exports/{dataset}"): "admin",
    ("GET", "/api/admin/fx-rates"): "admin",
    ("PUT", "/api/admin/fx-rates"): "admin",
    ("POST", "/api/admin/history-backfill/corporate-actions"): "admin",
    ("POST", "/api/admin/history-backfill/holidays"): "admin",
    ("POST", "/api/admin/history-backfill/holidays/remove"): "admin",
    ("GET", "/api/admin/history-backfill/progress"): "admin",
    ("POST", "/api/admin/history-backfill/upload"): "admin",
    ("GET", "/api/admin/history-intraday/progress"): "admin",
    ("GET", "/api/admin/chain-history/status"): "admin",
    ("GET", "/api/admin/history-import/progress"): "admin",
    ("GET", "/api/admin/incidents"): "admin",
    ("POST", "/api/admin/incidents"): "admin",
    ("PATCH", "/api/admin/incidents/{incident_id}"): "admin",
    ("GET", "/api/admin/login-events"): "admin",
    ("GET", "/api/admin/marketplace/charges"): "admin",
    ("POST", "/api/admin/marketplace/charges/{charge_id}/paid"): "admin",
    ("POST", "/api/admin/marketplace/charges/{charge_id}/void"): "admin",
    ("GET", "/api/admin/marketplace/payouts"): "admin",
    ("GET", "/api/admin/marketplace/payouts/{payout_id}/destination"): "admin",
    ("POST", "/api/admin/marketplace/payouts/{payout_id}/paid"): "admin",
    ("POST", "/api/admin/marketplace/payouts/{payout_id}/reject"): "admin",
    ("GET", "/api/admin/marketplace/pending"): "admin",
    ("GET", "/api/admin/marketplace/revenue"): "admin",
    ("POST", "/api/admin/marketplace/{listing_id}/publish"): "admin",
    ("POST", "/api/admin/marketplace/{listing_id}/reject"): "admin",
    ("GET", "/api/admin/overview"): "admin",
    ("GET", "/api/admin/plans"): "admin",
    ("GET", "/api/admin/readiness"): "admin",
    ("GET", "/api/admin/retention"): "admin",
    ("POST", "/api/admin/retention/run"): "admin",
    ("GET", "/api/admin/screener/audit"): "admin",
    ("GET", "/api/admin/tenants"): "admin",
    ("GET", "/api/admin/tenants/{tenant_id}"): "admin",
    ("PATCH", "/api/admin/tenants/{tenant_id}"): "admin",
    ("GET", "/api/ai/acknowledgement"): "member",
    ("POST", "/api/ai/acknowledgement"): S_OWN_ACK,
    ("GET", "/api/ai/actions"): "member",
    ("POST", "/api/ai/actions/{action_id}/approve"): "trader",
    ("POST", "/api/ai/actions/{action_id}/reject"): "trader",
    ("POST", "/api/ai/actions/{action_id}/snooze"): "trader",
    ("POST", "/api/ai/agent/ask"): S_COPILOT,
    ("POST", "/api/ai/analyze"): S_COPILOT,
    ("POST", "/api/ai/ask"): S_COPILOT,
    ("GET", "/api/ai/brief"): "member",
    ("POST", "/api/ai/chat"): S_COPILOT,
    ("GET", "/api/ai/chat/home"): "member",
    ("GET", "/api/ai/chat/history"): "member: the caller's own Copilot conversation (tenant and user)",
    ("DELETE", "/api/ai/chat/history"): S_OWN_COPILOT_CHAT,
    ("GET", "/api/ai/chat/sessions"): "member: the caller's own Copilot conversations (tenant and user)",
    ("PATCH", "/api/ai/chat/sessions/{session_id}"): "self: renames one of the caller's own Copilot conversations (404 for any other)",
    ("DELETE", "/api/ai/chat/sessions/{session_id}"): S_OWN_COPILOT_CHAT,
    ("PUT", "/api/ai/byok/key"): S_OWN_AI_KEY,
    ("DELETE", "/api/ai/byok/key/{provider}"): S_OWN_AI_KEY,
    ("PUT", "/api/ai/byok/prefs"): S_OWN_AI_KEY,
    ("GET", "/api/ai/byok/reports"): "member",
    ("DELETE", "/api/ai/byok/reports/{report_id}"): S_OWN_AI_KEY,
    ("GET", "/api/ai/byok/status"): "member",
    ("POST", "/api/ai/byok/test/{provider}"): S_OWN_AI_KEY,
    ("POST", "/api/ai/byok/acknowledge"): S_OWN_AI_KEY,
    ("POST", "/api/ai/byok/connect"): S_OWN_AI_KEY,
    ("DELETE", "/api/ai/byok/connection"): S_OWN_AI_KEY,
    ("GET", "/api/ai/byok/connection"): "member",
    ("GET", "/api/ai/platform/usage"): "member: the caller's own platform AI use only (tenant and user)",
    ("POST", "/api/ai/byok/copy-tenant-key"): "owner",
    ("PUT", "/api/ai/byok/limits"): S_OWN_AI_KEY,
    ("GET", "/api/ai/coach"): "member",
    ("GET", "/api/ai/concepts"): "member",
    ("GET", "/api/ai/concepts/{concept_id}"): "member",
    ("GET", "/api/ai/context"): "member",
    ("POST", "/api/ai/copilot"): S_COPILOT,
    ("GET", "/api/ai/drafts"): "member",
    ("POST", "/api/ai/drafts"): "trader",
    ("GET", "/api/ai/drafts/{draft_id}"): "member",
    ("POST", "/api/ai/drafts/{draft_id}/approve"): "trader",
    ("POST", "/api/ai/drafts/{draft_id}/backtest"): "trader",
    ("POST", "/api/ai/drafts/{draft_id}/reject"): "trader",
    ("POST", "/api/ai/interview/choose"): S_OWN_INTERVIEW,
    ("POST", "/api/ai/interview/deploy"): "trader",
    ("POST", "/api/ai/interview/plan"): S_OWN_INTERVIEW,
    ("GET", "/api/ai/interview/questions"): "member",
    ("POST", "/api/ai/interview/refine"): S_OWN_INTERVIEW,
    ("POST", "/api/ai/interview/start"): S_OWN_INTERVIEW,
    ("GET", "/api/ai/market-memory"): "member",
    ("POST", "/api/ai/market-memory/refresh"): "trader",
    ("GET", "/api/ai/preferences"): "member",
    ("PUT", "/api/ai/preferences"): S_OWN_AI_LANGUAGE,
    ("DELETE", "/api/ai/profile"): S_OWN_PROFILE,
    ("GET", "/api/ai/profile"): "member",
    ("DELETE", "/api/ai/provider"): "owner",
    ("GET", "/api/ai/provider"): "member",
    ("PUT", "/api/ai/provider"): "owner",
    ("POST", "/api/ai/regime"): S_COPILOT,
    ("GET", "/api/ai/regimes"): P_REGIMES,
    ("GET", "/api/ai/research"): "member",
    ("POST", "/api/ai/research"): S_COPILOT,
    ("GET", "/api/ai/research/{study_id}"): "member",
    ("POST", "/api/ai/strategist/adopt"): "trader",
    ("POST", "/api/ai/strategist/build"): S_COPILOT,
    ("POST", "/api/ai/strategist/parse"): S_COPILOT,
    ("POST", "/api/ai/strategist/study"): S_COPILOT,
    ("POST", "/api/ai/support/ask"): S_SUPPORT,
    ("GET", "/api/ai/thesis/history"): "member",
    ("GET", "/api/ai/thesis/report"): "member",
    ("GET", "/api/ai/thesis/{symbol}"): "member",
    ("GET", "/api/alert-channels"): "member",
    ("GET", "/api/alert-channels/deliveries"): "member",
    ("GET", "/api/alert-channels/push/public-key"): "member",
    ("DELETE", "/api/alert-channels/{channel_type}"): "trader",
    ("PUT", "/api/alert-channels/{channel_type}"): "trader",
    ("POST", "/api/alert-channels/{channel_type}/test"): "trader",
    ("GET", "/api/alert-webhooks"): "member: the caller's own webhooks only (AUD-G2.5)",
    ("POST", "/api/alert-webhooks"): "trader",
    ("DELETE", "/api/alert-webhooks/{webhook_id}"): "trader",
    ("POST", "/api/alert-webhooks/{webhook_id}/test"): "trader",
    # B8 (flag mobile_push): the caller's own phones for app notifications, inside the organisation's FCM channel
    ("GET", "/api/mobile/devices"): "member: the caller's own phones only (another member's phones are never listed; no token is returned)",
    ("POST", "/api/mobile/devices"): "self: registers the caller's own phone for notifications (a phone that changes hands is moved, never shared)",
    ("PATCH", "/api/mobile/devices/{device_id}"): "self: the name and notification kinds of the caller's own phone; another member's id answers 404",
    ("DELETE", "/api/mobile/devices/{device_id}"): "self: removes the caller's own phone; another member's id answers 404",
    ("POST", "/api/mobile/devices/{device_id}/test"): "self: a test notification to the caller's own phone; another member's id answers 404",
    ("GET", "/api/alerts/dead-letters"): "member",
    ("POST", "/api/alerts/deliveries/{delivery_id}/retry"): "trader",
    ("GET", "/api/alerts/email-opt-outs"): "member",
    ("DELETE", "/api/alerts/email-opt-outs/{opt_out_id}"): "trader",
    ("GET", "/api/alerts/policy"): "member",
    ("PUT", "/api/alerts/policy"): "trader",
    ("GET", "/api/alerts/rules"): "member",
    ("POST", "/api/alerts/rules"): "trader",
    ("GET", "/api/alerts/rules/{rule_id}/events"): "member",
    ("POST", "/api/alerts/rules/{rule_id}/{action}"): "trader",
    ("GET", "/api/alerts/rules/{rule_id}/then"): "member",
    ("PUT", "/api/alerts/rules/{rule_id}/then"): "trader",
    ("DELETE", "/api/alerts/rules/{rule_id}/then"): "trader",
    ("GET", "/api/alerts/rules/{rule_id}/then/intents"): "member",
    ("PUT", "/api/alerts/rules/{rule_id}/then/arm"): "trader",      # N1 X2: the template's own owner only (checked in the route)
    ("DELETE", "/api/alerts/rules/{rule_id}/then/arm"): "trader",   # N1 X2: the template's owner or the organisation OWNER
    ("GET", "/api/alerts/then"): "member",                   # review of X1b: every Then of the rules the caller sees, one read
    ("DELETE", "/api/alerts/telegram/link"): S_OWN_TELEGRAM,
    ("GET", "/api/alerts/telegram/link"): "member",
    ("GET", "/api/alerts/telegram/choice"): "member: TG-CAT - the organisation's own Telegram channel's message choice (read only)",
    ("PUT", "/api/alerts/telegram/choice"): "trader: TG-CAT - changes the organisation's own Telegram channel's message choice (its own channel row only)",
    ("POST", "/api/alerts/telegram/link-code"): S_OWN_TELEGRAM,
    # UX2 (#350): Connect Telegram with the platform bot - the caller's own state (read) and link start (a trader write)
    ("GET", "/api/alerts/telegram/connect"): "member",
    ("POST", "/api/alerts/telegram/connect"): "trader",
    ("POST", "/api/telegram/platform/webhook"): "public: the platform bot's Telegram webhook, authenticated by its secret header",
    ("GET", "/api/admin/telegram/platform"): "admin",
    ("POST", "/api/admin/telegram/platform/register"): "admin",
    ("GET", "/api/alerts/unsubscribe"): P_UNSUBSCRIBE,
    ("POST", "/api/alerts/unsubscribe"): P_UNSUBSCRIBE,
    ("GET", "/api/analytics/degradation"): "member",
    ("GET", "/api/analytics/summary"): "member",
    # REV-1 M2: the Performance page - the caller's own trades only
    ("GET", "/api/performance/summary"): "member",
    ("GET", "/api/performance/vs-backtest"): "member",
    ("GET", "/api/api-keys"): "member",
    ("POST", "/api/api-keys"): "owner",
    ("GET", "/api/api-keys/scopes"): P_API_SCOPES,
    ("DELETE", "/api/api-keys/{key_id}"): "owner",
    ("GET", "/api/audit-logs"): "member",
    ("GET", "/api/audit-logs/verify"): "admin",
    ("GET", "/api/auth/google/callback"): P_GOOGLE_SIGN_IN,
    ("GET", "/api/auth/google/start"): P_GOOGLE_SIGN_IN,
    ("GET", "/api/auth/invite/{token}"): P_SIGN_IN,
    ("POST", "/api/auth/invite/{token}/accept"): P_SIGN_IN,
    ("POST", "/api/auth/login"): P_SIGN_IN,
    ("GET", "/api/auth/login-history"): "member",
    ("POST", "/api/auth/logout"): S_OWN_ACCOUNT,
    ("POST", "/api/auth/logout-all"): S_OWN_ACCOUNT,
    ("POST", "/api/auth/logout-others"): S_OWN_ACCOUNT,
    ("GET", "/api/auth/me"): "member",
    ("POST", "/api/auth/mfa/backup-codes"): S_OWN_ACCOUNT,
    ("POST", "/api/auth/mfa/confirm"): S_OWN_ACCOUNT,
    ("POST", "/api/auth/mfa/disable"): S_OWN_ACCOUNT,
    ("POST", "/api/auth/mfa/enrol"): S_OWN_ACCOUNT,
    ("GET", "/api/auth/mfa/status"): "member",
    ("POST", "/api/auth/mfa/step-up"): S_OWN_ACCOUNT,
    ("POST", "/api/auth/mfa/verify"): P_SIGN_IN,
    ("POST", "/api/auth/password/change"): S_OWN_ACCOUNT,
    ("POST", "/api/auth/password/forgot"): P_SIGN_IN,
    ("GET", "/api/auth/password/reset/{token}"): P_SIGN_IN,
    ("POST", "/api/auth/password/reset/{token}"): P_SIGN_IN,
    ("GET", "/api/auth/providers"): P_SIGN_IN_PROVIDERS,
    ("GET", "/api/auth/facebook/callback"): P_SOCIAL_SIGN_IN,
    ("GET", "/api/auth/facebook/start"): P_SOCIAL_SIGN_IN,
    ("GET", "/api/auth/broker/upstox/start"): P_BROKER_SIGN_IN,
    ("GET", "/api/auth/broker/upstox/callback"): P_BROKER_SIGN_IN,
    ("GET", "/api/auth/broker/zerodha/start"): P_BROKER_SIGN_IN,
    ("GET", "/api/auth/broker/zerodha/callback"): P_BROKER_SIGN_IN,
    ("GET", "/api/auth/broker/fyers/start"): P_BROKER_SIGN_IN,
    ("GET", "/api/auth/broker/fyers/callback"): P_BROKER_SIGN_IN,
    ("POST", "/api/auth/social/pending"): P_SOCIAL_PENDING,
    ("POST", "/api/auth/social/link/confirm"): P_SOCIAL_PENDING,
    ("POST", "/api/auth/social/complete"): P_SOCIAL_PENDING,
    ("POST", "/api/auth/social/verify"): P_SOCIAL_PENDING,
    ("GET", "/api/auth/identities"): "member",
    ("DELETE", "/api/auth/identities/{provider_id}"): S_OWN_SIGN_IN_WAYS,
    ("POST", "/api/auth/google/link"): S_OWN_SIGN_IN_WAYS,
    ("POST", "/api/auth/facebook/link"): S_OWN_SIGN_IN_WAYS,
    ("POST", "/api/auth/broker/upstox/link"): S_OWN_SIGN_IN_WAYS,
    ("POST", "/api/auth/broker/zerodha/link"): S_OWN_SIGN_IN_WAYS,
    ("POST", "/api/auth/broker/fyers/link"): S_OWN_SIGN_IN_WAYS,
    ("POST", "/api/auth/refresh"): P_SIGN_IN,
    ("POST", "/api/auth/register"): P_SIGN_IN,
    ("GET", "/api/auth/sign-up-open"): P_SIGN_IN,
    ("POST", "/api/auth/invite-request"): P_INVITE_REQUEST,
    ("GET", "/api/auth/signup-invitation/{token}"): P_SIGN_IN,
    ("POST", "/api/auth/signup-invitation/{token}/accept"): P_SIGN_IN,
    ("GET", "/api/auth/scopes"): "member",
    ("GET", "/api/auth/sessions"): "member",
    ("DELETE", "/api/auth/sessions/{target_id}"): S_OWN_ACCOUNT,
    ("POST", "/api/auth/verify-email/resend"): S_OWN_ACCOUNT,
    ("POST", "/api/auth/verify-email/{token}"): P_SIGN_IN,
    ("POST", "/api/backtest"): S_BACKTEST,
    ("POST", "/api/backtest/bars"): S_BACKTEST_BARS,
    ("POST", "/api/backtest/monte-carlo"): S_BACKTEST,
    ("POST", "/api/backtest/optimize"): S_BACKTEST,
    ("GET", "/api/chain-history/coverage"): M_OWN_CHAIN_HISTORY,
    ("GET", "/api/chain-history/day"): M_OWN_CHAIN_HISTORY,
    ("GET", "/api/chain-history/range"): M_OWN_CHAIN_HISTORY,
    ("GET", "/api/chain-history/oi-range"): M_OWN_CHAIN_HISTORY,
    ("GET", "/api/chain-history/oi-replay"): M_OWN_CHAIN_HISTORY,
    ("GET", "/api/chain-history/expiries"): M_OWN_CHAIN_HISTORY,
    ("GET", "/api/backtest/option-chain/coverage"): "member",      # TM94-3: the organisation's own recorded rows and uploads only
    ("GET", "/api/backtest/option-chain/snapshots"): "member",     # TM94-3: the organisation's own recorded rows and uploads only
    ("POST", "/api/backtest/option-chain/snapshots"): "trader",
    ("POST", "/api/backtest/walk-forward"): S_BACKTEST,
    ("GET", "/api/backtests"): "member",
    ("GET", "/api/backtests/{run_id}"): "member",
    ("GET", "/api/billing"): "member",
    ("POST", "/api/billing/cancel"): "owner",
    ("GET", "/api/billing/plans"): P_PLANS,
    ("POST", "/api/billing/subscribe"): "owner",
    ("GET", "/api/billing/transactions"): "member",
    ("GET", "/api/billing/usage"): "member",
    ("POST", "/api/billing/webhooks/razorpay"): P_PAYMENT_WEBHOOK,
    ("GET", "/api/broker/available"): P_BROKER_CATALOGUE,
    ("GET", "/api/broker/catalog"): "member",
    ("GET", "/api/broker/connections"): "member",
    ("POST", "/api/broker/{broker}/connect"): "trader",
    ("POST", "/api/broker/{broker}/renew"): "trader",
    ("GET", "/api/broker/credentials"): "member",
    ("GET", "/api/broker/token-status"): "member",
    ("GET", "/api/broker/specs"): "member",
    ("GET", "/api/broker/upstox/oauth/callback"): P_OAUTH_CALLBACK,
    ("GET", "/api/broker/upstox/oauth/start"): "member",
    ("GET", "/api/broker/zerodha/oauth/callback"): P_OAUTH_CALLBACK,
    ("GET", "/api/broker/zerodha/oauth/start"): "member",
    ("GET", "/api/broker/fyers/oauth/callback"): P_OAUTH_CALLBACK,
    ("GET", "/api/broker/fyers/oauth/start"): "member",
    ("GET", "/api/broker/upstox/redirect-url"): "member",
    ("POST", "/api/broker/{name}/analytics-token/check"): "trader",
    ("DELETE", "/api/broker/{name}/analytics-token"): "trader",
    ("POST", "/api/broker/{name}/authenticate"): "trader",
    ("DELETE", "/api/broker/{name}/credentials"): "trader",
    ("POST", "/api/broker/{name}/credentials"): "trader",
    ("POST", "/api/broker/{name}/disconnect"): "trader",
    ("POST", "/api/broker/{name}/login-code"): "trader",
    ("GET", "/api/broker/{name}/login-url"): "member",
    ("POST", "/api/broker/{name}/smoke-test"): "trader",
    # Analyze a chart (flag chart_analyze): the caller's own chart images and analyses only (tenant and user)
    ("GET", "/api/chart-analyze/status"): "member: the caller's own usage against the plan limits and the upload rules",
    ("GET", "/api/chart-analyze/items"): "member: the caller's own chart analyses only (tenant and user, BT1b)",
    ("POST", "/api/chart-analyze/items"): S_OWN_CHART_ANALYSES,
    ("GET", "/api/chart-analyze/items/{item_id}"): "member: the caller's own chart analysis only (tenant and user)",
    ("GET", "/api/chart-analyze/items/{item_id}/image"): "member: the caller's own chart image only (tenant and user)",
    ("GET", "/api/chart-analyze/items/{item_id}/reading.png"): ("member: AiAlgoDesk's reading drawn on the candles stored with the caller's own "
                                                             "hybrid analysis only (tenant and user; reads only)"),
    ("POST", "/api/chart-analyze/items/{item_id}/analyze"): S_OWN_CHART_ANALYSES,
    ("GET", "/api/charts/workspace/events"): "member: the instrument master's expiries, the shared events calendar plus the caller's own organisation's entries, and his own event list (prefs); read-only (M76 MP-7)",
    ("GET", "/api/charts/workspace/watch"): "member: his own watch-card choices (prefs), his own square-off time and whether Telegram reaches his own chat; read-only (M76 MP-11)",
    ("PUT", "/api/charts/workspace/watch"): "self: replaces his own watch-card choices (prefs, per user); nothing placed, changed or blocked (M76 MP-11)",
    ("GET", "/api/charts/workspace/close-summary"): "member: his own trades, journal entries and journal settings of today (tenant and user); read-only (M76 MP-13)",
    ("POST", "/api/charts/workspace/entry-context"): "self: his own trades only (tenant and user; another's is 404); writes the area context on his own journal entries, never a trade or an order (M76 MP-14)",
    ("GET", "/api/charts/workspace/similar"): "member: his own closed trades and journal entries (tenant and user); read-only (M76 MP-14)",
    ("GET", "/api/chart-reader/strategies"): "member: the reader's strategy labels, the platform's model / effort / estimate and the caller's own cap and spend today (M86)",
    ("POST", "/api/chart-reader/read"): ("self: one read of AiAlgoDesk's chart of the shared lake (or his own private bars) or of the caller's own uploaded "
                                         "chart item (tenant and user); writes only his own usage row and a cache entry; read-only (M86)"),
    ("GET", "/api/chart-reader/items/{item_id}/chat"): "member: the caller's own chat on his own analysis (tenant and user; 404 otherwise); read-only (CA-CHAT)",
    ("POST", "/api/chart-reader/items/{item_id}/chat"): "self: his conditions checked on his own analysis with his own key and cap; writes only the chat on his own item and his own usage row (CA-CHAT)",
    ("DELETE", "/api/chart-reader/items/{item_id}/chat"): "self: clears the chat on his own analysis only (CA-CHAT)",
    ("POST", "/api/chart-analyze/workspace"): "self: his own workspace analyses only (the caller's items, his plan limits and AI key); the shared lake or his own private bars; read-only (M75 W-4)",
    ("GET", "/api/chart-analyze/items/{item_id}/strikes"): "member: the caller's own analysis + the caller's organisation's deployment settings (reads only)",
    ("DELETE", "/api/chart-analyze/items/{item_id}"): S_OWN_CHART_ANALYSES,
    ("POST", "/api/chart-analyze/items/{item_id}/share"): S_OWN_CHART_ANALYSES,
    ("DELETE", "/api/chart-analyze/items/{item_id}/share"): S_OWN_CHART_ANALYSES,
    ("GET", "/api/chart-analyze/shared/{token}"): ("member: a structure-only copy (no name, no price, no date, no picture) of an analysis its "
                                                   "owner shared with the caller's own organisation; a link of another organisation is a 404"),
    ("GET", "/api/charts/drawings"): "member",
    ("POST", "/api/charts/drawings"): S_OWN_DRAWINGS,
    ("GET", "/api/charts/drawings/export"): "member",
    ("POST", "/api/charts/drawings/import"): S_OWN_DRAWINGS,
    ("DELETE", "/api/charts/drawings"): S_OWN_DRAWINGS,
    ("DELETE", "/api/charts/drawings/{drawing_id}"): S_OWN_DRAWINGS,
    ("PUT", "/api/charts/drawings/{drawing_id}"): S_OWN_DRAWINGS,
    ("POST", "/api/charts/drawings/{drawing_id}/lock"): S_OWN_DRAWINGS,
    ("GET", "/api/charts/layouts"): "member",                   # CH5: the caller's own saved workspace layouts
    ("POST", "/api/charts/layouts"): S_OWN_LAYOUTS,
    ("PUT", "/api/charts/layouts/{layout_id}"): S_OWN_LAYOUTS,
    ("DELETE", "/api/charts/layouts/{layout_id}"): S_OWN_LAYOUTS,
    ("GET", "/api/charts/layers/market-zones"): "member",       # Z7a-3: the organisation's zone snapshots as of a time (read-only)
    ("GET", "/api/charts/layers/vsa"): "member",                # M99 P3: volume spread readings on the caller's own bars (read-only)
    ("GET", "/api/charts/layers/wyckoff"): "member",            # M99 P4: Wyckoff ranges and events on the caller's own bars (read-only)
    ("GET", "/api/charts/studies"): "member",                  # N4 CH6: ScreenQL studies from the shared lake bars as of a time (read-only)
    ("GET", "/api/charts/layers/price-action"): "member",       # N4 CH3: computed from the shared lake bars as of a time (read-only)
    ("GET", "/api/charts/layers/sd-zones"): "member",           # M97 PR-4: zones computed from the lake / own bars as of a time (read-only)
    ("GET", "/api/charts/layers/fib-ew"): "member",             # M99 P5: the user's own bars (store first, then the user's broker), read-only
    ("GET", "/api/charts/layers/amw-a1"): "member",             # AMW-BOT B3: the user's own bars, the AMW A1 drawing, read-only
    ("GET", "/api/charts/layers/amw-a1/timeframes"): "member",  # AMW-BOT: the timeframes AMW A1 counts on (owner 5 Dec), no read
    ("GET", "/api/charts/layers/vision-plan"): "member",        # owner 8 Dec: the stored vision plan (owner org + amw_vision), display only
    ("POST", "/api/copilot/amw-vision/read"): "self: queues one FULL vision read of the caller's own plan; the owner account only (checked in the route), others get a plain refusal",  # CP-AMW-AI
    ("GET", "/api/charts/layers/price-patterns"): "member",     # M99 P6: the user's own bars (store first, then the user's broker), read-only
    # M88-R: the shared daily market report - one stored report of the shared EOD files, the same for every member (no
    # tenant data, no AI call on read); its admin card is SUPER_ADMIN with two-factor
    ("GET", "/api/daily-report/latest"): "member: M88-R - the one shared stored report built from the shared EOD files; no organisation data",
    ("GET", "/api/daily-report/{report_id}/pdf"): "member: M88-R - the shared stored report as a PDF; no organisation data",
    # M89: his own "Daily market report on Telegram" choice, and the Stop button's signed link under the message
    ("GET", "/api/daily-report/telegram"): "member: M89 - the caller's own Telegram choice for the daily report and whether his own chat is connected",
    ("PUT", "/api/daily-report/telegram"): "self: M89 - turns the daily report on Telegram on / off for the caller only (his own prefs row)",
    ("GET", "/api/daily-report/telegram/stop"): "public: M89 Stop button - a page with one button; the signed token in the link is the credential",
    ("POST", "/api/daily-report/telegram/stop"): "public: M89 Stop button - the signed token (organisation and user) is the credential; it only turns that user's report off",
    ("GET", "/api/admin/daily-report"): "admin",
    ("PUT", "/api/admin/daily-report/settings"): "admin",
    ("POST", "/api/admin/daily-report/run"): "admin",
    ("POST", "/api/studies"): S_OWN_STUDIES,
    ("GET", "/api/studies"): "member: M77 SX-2 - the caller's own saved studies only (user_id and tenant)",
    ("GET", "/api/studies/{study_id}"): "member: M77 SX-2 - one of the caller's own studies; another member's reads as not found",
    ("GET", "/api/studies/{study_id}/json"): "member: M77 SX-2 - the caller's own study as a JSON file; another member's reads as not found",
    ("GET", "/api/studies/{study_id}/pdf"): "member: M77 SX-3 - the caller's own study as a PDF; another member's reads as not found",
    ("GET", "/api/studies/{study_id}/png"): "member: M77 SX-4 - the caller's own study charts as a PNG (store.get_own: tenant and user); another member's reads as not found",
    ("GET", "/api/studies/{study_id}/csv"): "member: M77 SX-5 - the caller's own study tables as CSV / ZIP (store.get_own: tenant and user); another member's reads as not found",
    ("GET", "/api/trigger-plans"): "member: M75 W-8 - the caller's own trigger plans only (trigger_plans.list_for_user: tenant and user)",
    ("POST", "/api/trigger-plans"): "trader: M75 W-8 - creates a plan owned by the caller in his own organisation",
    ("PUT", "/api/trigger-plans/{plan_id}"): "trader: M75 W-8 - edits one of the caller's own plans (trigger_plans.own: tenant and user); another member's reads as not found",
    ("PATCH", "/api/trigger-plans/{plan_id}/trigger"): "trader: BSK-CHG - changes the index / condition / level of one of the caller's own basket triggers (trigger_plans.own: tenant and user); another member's reads as not found",
    ("POST", "/api/trigger-plans/dry-run"): "trader: M76 MP-12 - a read-only dry run of the caller's own saved plan (trigger_plans.own: tenant and user) or of his draft; writes nothing (rolled back)",
    ("POST", "/api/trigger-plans/{plan_id}/{action}"): "trader: M75 W-8 - pause / resume / cancel one of the caller's own plans (trigger_plans.own); another member's reads as not found",
    ("DELETE", "/api/studies/{study_id}"): S_OWN_STUDIES,
    ("GET", "/api/charts/read"): "member: the caller's organisation's stored zones and his own private bars only (else the shared lake); read-only (AUD-T5)",
    ("POST", "/api/screener/board/context"): S_COMPUTE,          # U5 D3a: reference data + shared closes for the caller's symbols; stores nothing
    ("GET", "/api/charts/layers/trades"): "member",             # N4 CH4a: the caller's OWN PAPER trades only (user + organisation)
    ("GET", "/api/charts/contracts/basis"): "member",       # N4 CH4c: shared lake reference data (futures + spot closes)
    ("GET", "/api/charts/contracts/search"): "member",          # N4 CH4b: the instrument master (platform reference data)
    ("GET", "/api/charts/contracts/series"): "member",          # N4 CH4b: shared-lake daily F&O bars (shared-licensed sources only)
    ("GET", "/api/compliance/golive"): "admin",
    ("GET", "/api/compliance/overview"): "admin",
    ("PUT", "/api/compliance/golive/evidence"): "admin",
    ("GET", "/api/compliance/static-ips"): "member",
    ("PUT", "/api/compliance/static-ips"): "owner",
    ("GET", "/api/contract-notes"): "member",
    ("POST", "/api/contract-notes"): "trader",
    ("GET", "/api/contract-notes/{note_id}"): "member",
    ("GET", "/api/context/panel"): "member",
    ("GET", "/api/markets/overview"): "member: shared index and sector moves from the system lists and the shared end-of-day history; no tenant rows",
    ("GET", "/api/markets/lists/{key}"): "member: one shared system list's stocks with their end-of-day moves; no tenant rows",
    ("GET", "/api/terminal/status"): ("member: the Terminal status bar - the caller's own PAPER trades, own price connection and the "
                                      "organisation's kill switch state (tenant and user, TT-15)"),
    ("GET", "/api/terminal/conclusion"): ("member: the Terminal's Conclusion panel - the caller's own positions and orders today, "
                                          "the shared chart and OI readings and the organisation's broker check state (TERM-CON)"),
    ("POST", "/api/terminal/conclusion/summary"): ("self: TERM-CON C4 - an AI summary of the caller's own Conclusion read on his "
                                                   "own key; stores nothing, places no order"),
    # MO4 slice 3: the caller's own plan page + usage meter and his own discipline share card (flags ui_v2 + growth_v2)
    ("GET", "/api/growth/plan"): "member: the caller's own plan and usage (his own watchlists, scans, AI requests and analyses; the organisation's trading bots and backtests)",
    ("GET", "/api/growth/share/discipline-week"): "member: the caller's own discipline facts from his own PAPER trades; no names, no prices",
    # MO4 slice 4: the page dishes - the caller's own signals, PAPER positions, journal, lists and scans (+ shared daily history)
    ("GET", "/api/growth/dish/{page}"): "member: the caller's own signals, PAPER positions, journal, watchlists and scan matches; the chart story from the shared daily history",
    # Readiness C13: the referral flow (ui_v2 + referrals) and the onboarding e-mails' unsubscribe link
    ("GET", "/api/growth/referral"): "member: the caller's own invite code and link, and how many people joined through it (a count, never who)",
    ("POST", "/api/growth/referral/code"): S_OWN_REFERRAL,
    ("POST", "/api/growth/referral/claim"): S_OWN_REFERRAL,
    ("GET", "/api/growth/onboarding/unsubscribe"): P_ONBOARDING_UNSUBSCRIBE,
    ("POST", "/api/growth/onboarding/unsubscribe"): P_ONBOARDING_UNSUBSCRIBE,
    ("GET", "/api/admin/growth/referral-settings"): "admin",
    ("PUT", "/api/admin/growth/referral-settings"): "admin",
    # Readiness C13: the Learn section (ui_v2 + learn), the public marketing pages, the operator's video links
    ("GET", "/api/learn"): "member",
    ("GET", "/api/site/pages"): P_SITE_PAGES,
    ("GET", "/api/site/intro-video"): P_INTRO_VIDEO,
    ("GET", "/api/guest-demo"): P_GUEST_DEMO,
    ("GET", "/api/admin/learn/settings"): "admin",
    ("PUT", "/api/admin/learn/settings"): "admin",
    ("GET", "/api/custom-strategies"): "member",
    ("POST", "/api/custom-strategies"): "trader",
    ("POST", "/api/custom-strategies/parse"): S_PARSE_ONLY,
    ("POST", "/api/custom-strategies/draft"): "self: builds a draft from the words in the request; stores nothing",
    ("DELETE", "/api/custom-strategies/{strategy_id}"): "trader",
    ("GET", "/api/custom-strategies/{strategy_id}"): "member",
    ("PUT", "/api/custom-strategies/{strategy_id}"): "trader",
    ("GET", "/api/custom-strategies/{strategy_id}/versions"): "member",
    ("POST", "/api/custom-strategies/{strategy_id}/versions/{version_number}/rollback"): "trader",
    ("GET", "/api/decision/expected-move"): "member",
    ("GET", "/api/decision/exposure"): "member",
    ("GET", "/api/decision/positions"): "member",
    ("POST", "/api/decision/ruin"): S_COMPUTE,
    ("POST", "/api/decision/what-if"): S_OWN_WHATIF,
    ("GET", "/api/deployments"): "member",
    ("POST", "/api/deployments"): "trader",
    ("POST", "/api/deployments/preview-contract"): S_PREVIEW,
    ("DELETE", "/api/deployments/{deployment_id}"): "trader",
    ("GET", "/api/deployments/{deployment_id}"): "member",
    ("GET", "/api/deployments/{deployment_id}/why"): "member",
    ("GET", "/api/deployments/{deployment_id}/drawables"): "member",
    ("POST", "/api/deployments/{deployment_id}/vision"): "trader",
    ("GET", "/api/deployments/{deployment_id}/vision/{report_id}"): "member",
    ("GET", "/api/bot-vision/scorecard"): "member: the caller's own AI readings and costs only (BOT-VISION V5)",
    ("GET", "/api/bot-vision/notes"): "member: the caller's own watchman and trade-review notes only (BOT-VISION V6)",
    ("POST", "/api/bot-vision/readings/{reading_id}/feedback"): S_OWN_VISION,
    ("POST", "/api/bot-vision/readings/{reading_id}/lesson"): S_OWN_VISION,
    ("GET", "/api/setup-recall/trades/{trade_id}"): "member: the caller's own trade (tenant and user, else 404); matches only his own closed trades; bot timeframes from the organisation's own bots",
    ("GET", "/api/setup-recall/proposals/{action_id}"): "member: an entry proposal of the caller's organisation that is his own or organisation-wide (else 404); matches only his own closed trades",
    ("GET", "/api/paper/report-card"): "member: the caller's own closed PAPER trades only (tenant and user); bot names from the organisation's own bots",
    ("POST", "/api/deployments/{deployment_id}/pause"): "trader",
    ("POST", "/api/deployments/{deployment_id}/resume"): "trader",
    ("POST", "/api/deployments/{deployment_id}/stop"): "trader",
    ("GET", "/api/exports/{dataset}"): "owner",
    ("POST", "/api/feedback"): S_FEEDBACK,
    ("GET", "/api/support/help"): "member",
    ("GET", "/api/support/contact"): "member",
    ("POST", "/api/support/report"): S_REPORT,
    ("GET", "/api/fundamentals/calendar/upcoming"): P_FUNDAMENTALS,
    ("GET", "/api/fundamentals/companies"): P_FUNDAMENTALS,
    ("POST", "/api/fundamentals/companies"): "trader",
    ("GET", "/api/fundamentals/companies/{symbol}"): P_FUNDAMENTALS,
    ("PUT", "/api/fundamentals/companies/{symbol}"): "trader",
    ("GET", "/api/fundamentals/companies/{symbol}/alerts"): P_FUNDAMENTALS,
    ("GET", "/api/fundamentals/companies/{symbol}/analysis/balance-sheet"): P_FUNDAMENTALS,
    ("GET", "/api/fundamentals/companies/{symbol}/analysis/business-quality"): P_FUNDAMENTALS,
    ("GET", "/api/fundamentals/companies/{symbol}/analysis/cash-flow"): P_FUNDAMENTALS,
    ("POST", "/api/fundamentals/companies/{symbol}/analysis/dcf"): S_FUNDAMENTALS_MODEL,
    ("GET", "/api/fundamentals/companies/{symbol}/analysis/earnings-quality"): P_FUNDAMENTALS,
    ("GET", "/api/fundamentals/companies/{symbol}/analysis/event-impact"): P_FUNDAMENTALS,
    ("GET", "/api/fundamentals/companies/{symbol}/analysis/growth"): P_FUNDAMENTALS,
    ("GET", "/api/fundamentals/companies/{symbol}/analysis/post-earnings"): P_FUNDAMENTALS,
    ("GET", "/api/fundamentals/companies/{symbol}/analysis/pre-earnings"): P_FUNDAMENTALS,
    ("GET", "/api/fundamentals/companies/{symbol}/analysis/profitability"): P_FUNDAMENTALS,
    ("GET", "/api/fundamentals/companies/{symbol}/analysis/quarterly"): P_FUNDAMENTALS,
    ("GET", "/api/fundamentals/companies/{symbol}/analysis/red-flags"): P_FUNDAMENTALS,
    ("GET", "/api/fundamentals/companies/{symbol}/analysis/scenario"): P_FUNDAMENTALS,
    ("POST", "/api/fundamentals/companies/{symbol}/analysis/score"): S_FUNDAMENTALS_MODEL,
    ("POST", "/api/fundamentals/companies/{symbol}/analysis/sector-specific"): S_FUNDAMENTALS_MODEL,
    ("GET", "/api/fundamentals/companies/{symbol}/analysis/swot"): P_FUNDAMENTALS,
    ("POST", "/api/fundamentals/companies/{symbol}/analysis/valuation"): S_FUNDAMENTALS_MODEL,
    ("GET", "/api/fundamentals/companies/{symbol}/calendar"): P_FUNDAMENTALS,
    ("POST", "/api/fundamentals/companies/{symbol}/calendar"): "trader",
    ("GET", "/api/fundamentals/companies/{symbol}/card"): P_FUNDAMENTALS,
    ("GET", "/api/fundamentals/companies/{symbol}/corporate-actions"): P_FUNDAMENTALS,
    ("POST", "/api/fundamentals/companies/{symbol}/corporate-actions"): "trader",
    ("GET", "/api/fundamentals/companies/{symbol}/financials"): P_FUNDAMENTALS,
    ("POST", "/api/fundamentals/companies/{symbol}/financials"): "trader",
    ("POST", "/api/fundamentals/companies/{symbol}/financials/import"): "trader",
    ("GET", "/api/fundamentals/companies/{symbol}/qualitative-factors"): P_FUNDAMENTALS,
    ("POST", "/api/fundamentals/companies/{symbol}/qualitative-factors"): "trader",
    ("POST", "/api/fundamentals/companies/{symbol}/refresh"): "trader",
    ("GET", "/api/fundamentals/companies/{symbol}/report"): P_FUNDAMENTALS,
    ("GET", "/api/fundamentals/companies/{symbol}/sector-metrics"): P_FUNDAMENTALS,
    ("POST", "/api/fundamentals/companies/{symbol}/sector-metrics"): "trader",
    ("GET", "/api/fundamentals/companies/{symbol}/shareholding"): P_FUNDAMENTALS,
    ("POST", "/api/fundamentals/companies/{symbol}/shareholding"): "trader",
    ("POST", "/api/fundamentals/fusion"): S_FUNDAMENTALS_MODEL,
    ("GET", "/api/fundamentals/providers"): P_FUNDAMENTALS,
    ("POST", "/api/fundamentals/refresh"): "trader",
    ("POST", "/api/fundamentals/screener"): S_FUNDAMENTALS_MODEL,
    ("GET", "/api/fundamentals/sector-metrics/specs"): P_FUNDAMENTALS,
    ("GET", "/api/fundamentals/sectors"): P_FUNDAMENTALS,
    ("GET", "/api/fundamentals/sectors/{sector}/peers"): P_FUNDAMENTALS,
    ("GET", "/api/fx/rates"): "member",
    ("GET", "/api/instrument-master/expiries"): "member",
    ("GET", "/api/instrument-master/search"): "member",
    ("GET", "/api/instrument-master/status"): "member",
    ("GET", "/api/instrument-master/strikes"): "member",
    ("POST", "/api/instrument-master/sync"): "admin",
    ("GET", "/api/instruments"): P_INSTRUMENTS,
    ("GET", "/api/instruments/{symbol}"): P_INSTRUMENTS,
    ("GET", "/api/journal/review"): "member",
    ("GET", "/api/journal/settings"): "member",
    ("PUT", "/api/journal/settings"): S_OWN_JOURNAL,
    ("PATCH", "/api/journal/tags/{tag_id}"): S_OWN_JOURNAL,
    ("GET", "/api/journal/trades/{trade_id}"): "member",
    ("POST", "/api/journal/trades/{trade_id}/tags"): S_OWN_JOURNAL,
    ("GET", "/api/journal/week"): "member",
    # M62 JN-2: the caller's own journal layer - notes, own tags, checklist, images, manual (outside-AiAlgoDesk) entries and the
    # chart snapshots of his own trades; journal data only (no order, position or broker is touched)
    ("PATCH", "/api/journal/trades/{trade_id}/notes"): S_OWN_JOURNAL_LAYER,
    ("PATCH", "/api/journal/trades/{trade_id}/user-tags"): S_OWN_JOURNAL_LAYER,
    ("PATCH", "/api/journal/trades/{trade_id}/checklist"): S_OWN_JOURNAL_LAYER,
    ("POST", "/api/journal/trades/{trade_id}/attachments"): S_OWN_JOURNAL_LAYER,
    ("GET", "/api/journal/trades/{trade_id}/chart"): "member: a chart snapshot of the caller's own trade only",
    ("PATCH", "/api/journal/manual/{manual_id}/notes"): S_OWN_JOURNAL_LAYER,
    ("PATCH", "/api/journal/manual/{manual_id}/user-tags"): S_OWN_JOURNAL_LAYER,
    ("PATCH", "/api/journal/manual/{manual_id}/checklist"): S_OWN_JOURNAL_LAYER,
    ("POST", "/api/journal/manual/{manual_id}/attachments"): S_OWN_JOURNAL_LAYER,
    ("GET", "/api/journal/manual/{manual_id}/chart"): "member: a chart snapshot of the caller's own manual entry only",
    ("POST", "/api/journal/manual"): S_OWN_JOURNAL_LAYER,
    ("GET", "/api/journal/manual"): "member: the caller's own manual journal entries only",
    ("GET", "/api/journal/manual/{manual_id}"): "member: the caller's own manual journal entry only",
    ("DELETE", "/api/journal/manual/{manual_id}"): S_OWN_JOURNAL_LAYER,
    # M88: the import reads only the uploaded file and the caller's own manual entries / imports; it writes his own rows
    ("POST", "/api/journal/import/preview"): "self: any member may preview a file of his own trades; it reads only his own journal entries",
    ("POST", "/api/journal/import"): S_OWN_JOURNAL_LAYER,
    ("GET", "/api/journal/trades/{trade_id}/checkin"): S_OWN_CHECKIN_READ,
    ("PUT", "/api/journal/trades/{trade_id}/checkin"): S_OWN_JOURNAL_LAYER,
    ("POST", "/api/journal/trades/{trade_id}/checkin/notes"): S_OWN_JOURNAL_LAYER,
    ("POST", "/api/journal/trades/{trade_id}/checkin/dismiss"): S_OWN_JOURNAL_LAYER,
    ("GET", "/api/journal/manual/{manual_id}/checkin"): S_OWN_CHECKIN_READ,
    ("PUT", "/api/journal/manual/{manual_id}/checkin"): S_OWN_JOURNAL_LAYER,
    ("POST", "/api/journal/manual/{manual_id}/checkin/notes"): S_OWN_JOURNAL_LAYER,
    ("POST", "/api/journal/manual/{manual_id}/checkin/dismiss"): S_OWN_JOURNAL_LAYER,
    ("GET", "/api/journal/checkins/waiting"): "member: the caller's own entries waiting for his check-in only",
    ("GET", "/api/journal/daily"): "member: the day's card over the caller's own journal only",
    ("GET", "/api/journal/review/extras"): "member: the week's additions over the caller's own journal only",
    ("GET", "/api/journal/monthly"): "member: the month over the caller's own journal only",
    ("PUT", "/api/journal/reflection"): S_OWN_JOURNAL_LAYER,
    ("GET", "/api/journal/proof"): "member: the caller's own proof facts and entries only",
    ("POST", "/api/journal/proof"): S_OWN_JOURNAL_LAYER,
    ("PUT", "/api/journal/proof/pin"): S_OWN_JOURNAL_LAYER,
    ("DELETE", "/api/journal/proof/{proof_id}"): S_OWN_JOURNAL_LAYER,
    ("GET", "/api/journal/plans"): "member: the caller's own if-then plans and goals only",
    ("POST", "/api/journal/plans"): S_OWN_JOURNAL_LAYER,
    ("PATCH", "/api/journal/plans/{plan_id}"): S_OWN_JOURNAL_LAYER,
    ("DELETE", "/api/journal/plans/{plan_id}"): S_OWN_JOURNAL_LAYER,
    ("GET", "/api/journal/today"): "member: the Journal's Today over the caller's own journal only",
    ("POST", "/api/journal/broker-sync"): ("self: P2-8 J1-1 - reads the caller's own broker sessions' trade books (read-only) into "
                                           "his own journal; never another member's session or entries"),
    ("GET", "/api/journal/manual/{manual_id}/trade-chart"): "member: the chart of the caller's own manual entry only (Daily bars from the shared EOD files)",
    ("GET", "/api/journal/manual/{manual_id}/trade-chart.png"): "member: the chart image of the caller's own manual entry only",
    ("GET", "/api/journal/attachments/{attachment_id}"): "member: the caller's own journal image only",
    ("DELETE", "/api/journal/attachments/{attachment_id}"): S_OWN_JOURNAL_LAYER,
    # M62 JN-3: the caller's own journal list, statistics and export (his AiAlgoDesk trades and his own outside-AiAlgoDesk entries)
    ("GET", "/api/journal/entries"): "member: the caller's own journal entries only",
    ("GET", "/api/journal/stats"): "member: statistics over the caller's own journal entries only",
    ("GET", "/api/journal/export"): "member: a CSV / PDF of the caller's own journal entries only",
    ("POST", "/api/kill-switch/emergency-exit"): "trader",
    ("POST", "/api/kill-switch/global/disengage"): "admin",
    ("POST", "/api/kill-switch/global/engage"): "admin",
    ("GET", "/api/kill-switch/status"): "member",
    ("POST", "/api/kill-switch/strategy/{strategy_id}/disengage"): "trader",
    ("POST", "/api/kill-switch/strategy/{strategy_id}/engage"): "trader",
    ("POST", "/api/kill-switch/tenant/disengage"): "trader",
    ("POST", "/api/kill-switch/tenant/engage"): "trader",
    ("GET", "/api/legal/acceptance"): "member",
    ("POST", "/api/legal/acceptance"): S_OWN_LEGAL,
    ("GET", "/api/legal/documents"): P_LEGAL,
    ("GET", "/api/legal/documents/{slug}"): P_LEGAL,
    ("GET", "/api/live/stream"): "member",
    ("GET", "/api/live/hub"): "member: the state of the caller's own broker connection for prices (no ids)",
    ("PUT", "/api/live/ticks"): ("self: the caller's own tab's list of symbols for live prices, kept a few minutes under the caller's "
                                 "id; prices come only from the caller's own broker connection"),
    ("POST", "/api/market-data/candles"): S_OWN_MARKET_DATA,
    ("GET", "/api/market-data/data-tier"): "member",
    # M86 D2: shared end-of-day reads (NSE bhavcopy rows only) for a signed-in member without a broker
    ("GET", "/api/market-data/eod/closes"): "member",
    ("GET", "/api/market-data/eod/bars"): "member",
    ("GET", "/api/market-data/eod/chain"): "member",
    ("GET", "/api/market-data/history"): "member",
    ("GET", "/api/market-data/ltp"): "member",
    ("POST", "/api/market-data/quotes"): S_OWN_MARKET_DATA,
    ("GET", "/api/market-data/position-quotes"): "member",
    ("POST", "/api/market-data/option-chains"): S_OWN_MARKET_DATA,
    ("GET", "/api/market-data/sources"): "member",
    # C1: the owner's read-only probe of one chart's broker calls (counts only) - SUPER_ADMIN + two-factor.
    ("GET", "/api/admin/market-data/probe-candles"): "admin",
    ("GET", "/api/market-holidays"): "member",
    ("POST", "/api/market-holidays"): "admin",
    ("DELETE", "/api/market-holidays/{holiday_id}"): "admin",
    ("GET", "/api/market/strip"): "member",
    ("GET", "/api/marketplace"): "member",
    ("GET", "/api/marketplace/earnings"): "member",
    ("POST", "/api/marketplace/listings"): "trader",
    ("GET", "/api/marketplace/listings/mine"): "member",
    ("PUT", "/api/marketplace/listings/{listing_id}/price"): "trader",
    ("POST", "/api/marketplace/listings/{listing_id}/submit"): "trader",
    ("POST", "/api/marketplace/listings/{listing_id}/unlist"): "trader",
    ("GET", "/api/marketplace/payouts"): "member",
    ("POST", "/api/marketplace/payouts"): "owner",
    ("GET", "/api/marketplace/purchases"): "member",
    ("GET", "/api/marketplace/subscriptions"): "member",
    ("GET", "/api/marketplace/terms"): "member",
    ("GET", "/api/marketplace/{listing_id}"): "member",
    ("POST", "/api/marketplace/{listing_id}/subscribe"): "trader",
    ("POST", "/api/marketplace/{listing_id}/unsubscribe"): "trader",
    # UI2-4a1: the caller's own UI preferences (chart theme, grid, colours), per tenant and user
    ("GET", "/api/me/amw-breakout/status"): "member: AMW scan status for the calling tenant and user",
    ("GET", "/api/me/prefs"): "member: the caller's own preferences only (tenant and user)",
    ("GET", "/api/me/export"): "member: AUD-G1.1 - the caller's own rows only (user_id and tenant), secrets never included",
    ("GET", "/api/me/erase"): "member: AUD-G1.1 - the caller's own Delete my account request only",
    ("POST", "/api/me/erase"): "self: AUD-G1.1 - asks to erase the caller's own account (password + ERASE); no route names another user",
    ("DELETE", "/api/me/erase"): "self: AUD-G1.1 - cancels the caller's own request only; no route names another user",
    ("GET", "/api/me/nominee"): "member: P3-4-B10 - the caller's own nominee row only (user and tenant); no route names another user",
    ("PUT", "/api/me/nominee"): "self: P3-4-B10 - saves the caller's own nominee; no route names another user",
    ("DELETE", "/api/me/nominee"): "self: P3-4-B10 - removes the caller's own nominee only; no route names another user",
    ("PUT", "/api/me/prefs/{namespace}"): S_OWN_PREFS,
    # UI2-7: the caller's own setup wizard progress (the `setup` preferences plus steps worked out from their own rows)
    ("GET", "/api/me/setup"): "member: the caller's own setup progress only (tenant and user)",
    ("GET", "/api/me/broker-book"): "member: the caller's own broker sessions only (tenant and user); reads only",
    ("GET", "/api/me/notices"): "member: the caller's own one-time notices only (tenant and user; TT12-1)",
    ("POST", "/api/me/notices/{notice_id}/seen"): S_OWN_PREFS,
    ("GET", "/api/me/trade-settings"): "member: M68 PR-0 - the caller's own Trade settings only (tenant and user)",
    ("PUT", "/api/me/trade-settings"): "self: M68 PR-0 - saves only the caller's own Trade settings (tenant and user); no route names another user",
    ("PUT", "/api/me/setup"): S_OWN_PREFS,
    # MO4: the daily rhythm - the caller's own digests (own trades, signals, journal; the organisation's market memory and
    # events) and the caller's own Telegram choice
    # AUD-T1: the caller's own open positions with the nearest area, expiry and a chip from his own stop (read-only)
    ("GET", "/api/today/my-day"): "member: the caller's own open positions (tenant and user) with the organisation's market reads",
    ("GET", "/api/rhythm/today"): "member: the caller's own digest (own trades, signals and journal; the organisation's market reads)",
    ("GET", "/api/rhythm/settings"): "member: the caller's own daily-rhythm choice and whether Telegram reaches the caller's own chat",
    ("PUT", "/api/rhythm/settings"): S_OWN_PREFS,
    # M72 PR-7: the caller's own Copilot watch choices (own prefs; whether Telegram reaches the caller's own chat).
    ("GET", "/api/copilot-watch/settings"): "member: the caller's own Copilot watch choices and whether Telegram reaches the caller's own chat",
    ("PUT", "/api/copilot-watch/settings"): S_OWN_PREFS,
    # M72 PR-11: what the Copilot remembers about the caller (own prefs) and suggestions from the caller's own rows.
    ("GET", "/api/copilot-memory"): "member: the caller's own Copilot memory and suggestions from the caller's own watchlists, trades and questions",
    ("PUT", "/api/copilot-memory"): S_OWN_PREFS,
    ("DELETE", "/api/copilot-memory"): "self: deletes the caller's own Copilot memory (works whatever the flags)",
    ("GET", "/api/news-events"): P_NEWS_EVENTS,
    ("POST", "/api/news-events"): "trader",
    ("DELETE", "/api/news-events/{event_id}"): "trader",
    ("GET", "/api/news-events/{event_id}"): P_NEWS_EVENTS,
    ("POST", "/api/news-feed/classify"): S_NEWS_CLASSIFY,
    ("POST", "/api/news-feed/feedback/mine"): S_OWN_VERDICTS,
    ("GET", "/api/news-feed/feedback/summary"): "member",
    ("GET", "/api/news-feed/items"): "member",
    ("POST", "/api/news-feed/items/{item_id}/feedback"): S_OWN_VERDICTS,
    ("POST", "/api/news-feed/refresh"): "admin",
    ("PUT", "/api/news-feed/sources/{source_id}"): "admin",
    ("GET", "/api/news-feed/status"): "member",
    ("GET", "/api/notifications"): "member",
    ("POST", "/api/notifications/read-all"): S_READ_MARKS,
    ("POST", "/api/notifications/{notification_id}/read"): S_READ_MARKS,
    ("POST", "/api/option-chain/analyze"): S_COMPUTE,
    ("GET", "/api/option-chain/analyses"): ("member: the six option chain analyses from the organisation's broker session (or, with "
                                            "the own-broker tier on, the caller's own) plus the organisation's collector snapshots (or, with that "
                                            "tier, the caller's own earlier reads only); stores the usage count and, with that tier, "
                                            "the caller's own read under his tenant and user (OC2 / B1, flag ui_v2)"),
    ("GET", "/api/option-chain/charts"): ("member: the Option chain chart series from the organisation's broker session (or, with the "
                                          "own-broker tier on, the caller's own) plus the organisation's collector snapshots (or, with that "
                                          "tier, the caller's own earlier reads only); stores the usage count and, with that tier, the "
                                          "caller's own read under his tenant and user (OC5 / B1, flag ui_v2)"),
    # OC3 (flag ui_v2): the caller's question -> an analysis spec evaluated on the option chain read through a broker session
    ("POST", "/api/option-chain/ask"): ("self: an Ask AI read for the caller - the AI writes an analysis spec, the server evaluates it on "
                                        "the option chain; stores only the metered AI call and an audit row; no order (rate limited)"),
    ("GET", "/api/option-chain/banners"): "member",
    ("POST", "/api/option-chain/eval"): ("self: evaluates the caller's own analysis spec on the option chain read through a broker "
                                         "session; no AI, stores nothing (rate limited)"),
    ("POST", "/api/option-chain/greeks"): S_COMPUTE,
    ("GET", "/api/option-chain/{underlying}/alerts"): "member",
    ("POST", "/api/option-chain/{underlying}/alerts/mute-today"): "trader",
    ("POST", "/api/option-chain/{underlying}/alerts/resume"): "trader",
    ("POST", "/api/option-chain/{underlying}/alerts/snooze"): "trader",
    ("POST", "/api/option-chain/{underlying}/alerts/test"): "trader",
    ("GET", "/api/option-chain/{underlying}/banner"): "member",
    ("GET", "/api/option-chain/{underlying}/expiries"): "member",
    ("GET", "/api/option-chain/{underlying}/hub"): "member",      # FNO-3: the instrument master's F&O facts (platform-wide data)
    ("GET", "/api/option-chain/{underlying}/futures"): "member",  # FNO-3: futures quotes through the organisation's / the user's own (BT1) broker session
    ("GET", "/api/option-chain/{underlying}/live"): "member",
    ("GET", "/api/option-chain/{underlying}/history"): "member",
    ("GET", "/api/option-chain/{underlying}/settings"): "member",
    ("PUT", "/api/option-chain/{underlying}/settings"): "owner",
    ("GET", "/api/option-chain/{underlying}/strikes"): "member",
    ("POST", "/api/options-builder/basket"): S_COMPUTE,
    ("GET", "/api/options-builder/catalog"): "member",
    ("POST", "/api/options-builder/evaluate"): S_COMPUTE,
    ("GET", "/api/options-builder/strategies"): "member",
    ("POST", "/api/options-builder/strategies"): "trader",
    ("DELETE", "/api/options-builder/strategies/{strategy_id}"): "trader",
    ("GET", "/api/options-builder/strategies/{strategy_id}"): "member",
    ("POST", "/api/options-builder/suggest"): S_COMPUTE,
    ("POST", "/api/options-builder/template"): S_COMPUTE,
    ("GET", "/api/orders"): "member",
    ("GET", "/api/orders/{order_id}/events"): "member",
    ("GET", "/api/paper/account"): "member",
    ("GET", "/api/paper/experience"): "member",
    ("GET", "/api/paper/fno/contract"): "member",           # FNO-1: the instrument master's contract (platform-wide data)
    ("GET", "/api/paper/fno/held"): "member: the caller's own open PAPER option positions only (tenant and user)",
    ("GET", "/api/paper/fno/broker-app"): "member: whether Trade in your broker app is on, the organisation's broker name and Kite's public key; reads only",
    ("GET", "/api/paper/fno/live-status"): "member: whether the caller's own LIVE ticket order can go (the owner's switches, his own broker session)",
    ("POST", "/api/paper/fno/order"): "trader",              # FNO-1: one PAPER order from the chain's ticket
    ("GET", "/api/paper/fno/resting"): "member: the caller's own waiting orders and armed exits only (tenant and user, TM-2)",
    ("POST", "/api/paper/fno/resting/exit"): "trader",       # TM-2: a stop / target on the caller's own position (404 other tenant, 403 another member's)
    ("POST", "/api/paper/fno/resting/{order_id}/cancel"): "trader",   # TM-2: the caller's own waiting order (404 otherwise)
    ("GET", "/api/paper/fno/group-exits"): "member: the caller's own combined exits only (tenant and user, CX)",
    ("POST", "/api/paper/fno/group-exits/preview"): "trader",        # CX: a preview over the caller's own open positions; stores nothing
    ("POST", "/api/paper/fno/group-exits"): "trader",                # CX: a combined exit on the caller's own open positions only
    ("POST", "/api/paper/fno/group-exits/{exit_id}/edit"): "trader", # CX: the caller's own armed combined exit (404 otherwise)
    ("POST", "/api/paper/fno/group-exits/{exit_id}/cancel"): "trader",   # CX: the caller's own armed combined exit (404 otherwise)
    ("POST", "/api/paper/fno/order/preview"): "trader",
    ("POST", "/api/paper/fno/order/checks"): "trader",          # M76 MP-2: read-only facts for the check card (flag trade_warnings)
    ("POST", "/api/paper/fno/order/checks/accept"): "trader",   # M76 MP-2: "accepted today" for his own lines (Redis, no order)
    # FNO-2: the basket's numbers (instrument master + the body); TERM-2 R2 / R4 (flags term_whatif / term_margin_pair):
    # also the caller's OWN open PAPER legs (tenant and user) and his own funds - stores nothing, changes no order.
    ("POST", "/api/paper/fno/basket/evaluate"): S_OWN_WHATIF,
    ("POST", "/api/paper/fno/positions/payoff"): S_OWN_WHATIF,  # owner 4 Dec: the payoff of the caller's OWN open PAPER legs; reads only
    ("POST", "/api/paper/fno/roll/preview"): "trader",         # TERM-2 R1: the caller's own open legs (404 other tenant, 403 another member's); reads only
    ("GET", "/api/paper/fno/basket/settings"): "member: the caller's own options settings (their deployments) only",
    ("POST", "/api/paper/fno/basket/preview"): "trader",
    ("POST", "/api/paper/fno/basket/execute"): "trader",       # FNO-2: every leg one PAPER order, hedge legs first
    ("POST", "/api/paper/fno/basket/broker-link"): S_COMPUTE,  # the legs pre-filled for the user's broker app; sends nothing
    ("POST", "/api/paper/fno/basket/close-filled"): "trader",  # TM Part 7: the caller's own legs (404 other tenant, 403 another member's), shorts first
    ("POST", "/api/paper/fno/positions/{trade_id}/exit-leg"): "trader",    # TT-8: the caller's own leg (404 other tenant, 403 another member's)
    ("POST", "/api/paper/fno/positions/{trade_id}/exit-group"): "trader",  # TT-8: the caller's own basket, sold legs first
    ("POST", "/api/paper/fno/positions/{trade_id}/exit-part"): "trader",   # TT-9: the caller's own position (404 other tenant, 403 another member's)
    ("POST", "/api/paper/fno/positions/{trade_id}/reverse"): "trader",     # TT-9: the holder's own position only (404 other tenant, 403 anyone else)
    ("POST", "/api/paper/fno/resting/{order_id}/modify"): "trader",        # TT-10: the caller's own waiting order (404 otherwise)
    ("GET", "/api/paper/fno/settlement"): "member: the caller's own open stock F&O positions only (delivery warning)",
    ("GET", "/api/fno/expiry-checklist"): "member: the caller's own open F&O positions expiring today or next session only (AUD-T2)",
    ("GET", "/api/trading/incomplete"): "member: the caller's own incomplete multi-leg orders only (SE-7)",
    ("POST", "/api/trading/incomplete/{group_id}/answer"): "trader",   # SE-7: his own order (404 other tenant, 403 another member's)
    ("GET", "/api/paper/fno/risk-budget"): "member: the caller's own effective risk settings only (8b-d, the risk line)",
    ("GET", "/api/paper/fno/setup-strikes"): "member: the caller's own signal and own deployments only (8b-a)",
    ("GET", "/api/paper/fno/event-risk"): "member: the shared events calendar plus the caller's own organisation's entries only (8b-d)",
    ("POST", "/api/paper/fno/journal/link"): "trader",        # 8b-k: his own signal on his own PAPER F&O trades' journal rows only
    ("GET", "/api/paper/fno/journal/drafts"): "member: the caller's own closed PAPER F&O trades and journal rows only (8b-k)",
    ("POST", "/api/paper/fno/contracts"): S_COMPUTE,         # FNO-4: saved contracts read from the instrument master (platform-wide data)
    ("GET", "/api/paper/fno/positions/groups"): "member: the caller's own open PAPER legs grouped (tenant and user)",
    ("POST", "/api/paper/experience/opt-out"): "trader",
    ("PUT", "/api/paper/account"): "trader",
    ("GET", "/api/paper/ladder"): "member",
    ("POST", "/api/paper/pause"): "trader",
    ("GET", "/api/paper/plans"): "member",
    ("POST", "/api/paper/resume"): "trader",
    ("GET", "/api/paper/risk"): "member",
    ("PUT", "/api/paper/risk"): "trader",
    ("POST", "/api/paper/ticket"): "trader",
    ("POST", "/api/paper/ticket/preview"): "trader",
    ("GET", "/api/portfolio/exposure"): "member",
    ("GET", "/api/portfolio/risk"): "member",               # N1 F1: the caller's own PAPER book only
    ("GET", "/api/positions"): "member",
    ("GET", "/api/positions/greeks"): "member",
    ("GET", "/api/positions/closed"): "member",
    ("POST", "/api/positions/{trade_id}/exit-now"): "trader",
    ("POST", "/api/positions/{trade_id}/closed-at-broker"): "trader",
    ("POST", "/api/positions/{trade_id}/mark-price"): "trader",
    ("POST", "/api/price-action/patterns"): S_COMPUTE,
    ("POST", "/api/price-action/reversal"): S_COMPUTE,
    ("POST", "/api/price-action/reversal-markers"): S_COMPUTE,
    ("POST", "/api/price-action/structure"): S_COMPUTE,
    ("GET", "/api/public/v1/account"): "key",
    ("GET", "/api/public/v1/backtests"): "key",
    ("GET", "/api/public/v1/docs"): P_API_DOCS,
    ("GET", "/api/public/v1/instruments/search"): "key",
    ("GET", "/api/public/v1/orders"): "key",
    ("GET", "/api/public/v1/positions"): "key",
    ("GET", "/api/public/v1/risk/events"): "key",
    ("GET", "/api/public/v1/risk/limits"): "key",
    ("GET", "/api/public/v1/signals"): "key",
    ("POST", "/api/public/v1/signals"): "key",
    ("GET", "/api/public/v1/strategies"): "key",
    ("GET", "/api/public/v1/trades"): "key",
    ("POST", "/api/pwa/events"): P_PWA,
    ("POST", "/api/pwa/vitals"): "public: AUD-G1.5 Core Web Vitals of one page view - closed labels only, no identity (rate limited)",
    ("POST", "/api/quant/exposure"): S_COMPUTE,
    ("POST", "/api/quant/factors"): S_QUANT,
    ("POST", "/api/quant/risk"): S_QUANT,
    ("GET", "/api/readiness"): "member",
    ("GET", "/api/reconciliation/status"): "member",
    ("POST", "/api/reconciliation/{broker_name}"): "trader",
    ("GET", "/api/risk-guardian/events"): "member",
    ("POST", "/api/risk-guardian/events"): "trader",
    ("DELETE", "/api/risk-guardian/events/{event_id}"): "trader",
    ("GET", "/api/risk-guardian/status"): "member",
    ("GET", "/api/risk-settings"): "member",
    ("PUT", "/api/risk-settings"): "trader",
    ("GET", "/api/risk-settings/ceilings"): "member",
    ("GET", "/api/risk-settings/loss-streak"): "member",
    ("GET", "/api/risk-settings/stagnation"): "member",      # M99 P7: the caller's own positions only (get_current_user)
    ("GET", "/api/risk-settings/limits"): "member",
    ("PUT", "/api/risk-settings/limits"): "trader",
    ("POST", "/api/risk-settings/loss-streak/resume"): "trader",
    ("POST", "/api/risk-settings/size-calculator"): "self: M94 R1 position-size calculator - sizes the typed values only; reads no settings, stores nothing",
    ("POST", "/api/risk/evaluate"): S_COMPUTE,
    ("GET", "/api/risk/events"): "member",
    ("GET", "/api/risk/limits"): "member",
    ("PUT", "/api/risk/limits"): "owner",
    ("DELETE", "/api/risk/limits/{limit_id}"): "owner",
    ("POST", "/api/scanner/ai/plan"): "trader",
    ("POST", "/api/scanner/ai/read"): "trader",
    ("POST", "/api/scanner/run"): S_COMPUTE,
    ("GET", "/api/screener/breakouts/catalog"): "member",
    ("GET", "/api/screener/breakouts/fitness"): "member",
    ("POST", "/api/screener/breakouts/run"): "trader",
    ("GET", "/api/screener/evidence/runs/{run_id}"): "member",
    ("GET", "/api/screener/evidence/{evidence_id}"): "member",
    ("GET", "/api/screener/evidence/{evidence_id}/image.png"): "member",
    ("GET", "/api/screener/evidence/{evidence_id}/replay"): "member",  # U8 EV3: the pack recomputed from the shared lake (readable rule)
    ("POST", "/api/screener/evidence/{evidence_id}/telegram"): S_OWN_EVIDENCE_TELEGRAM,
    ("GET", "/api/screener/library/mirrors"): "member",
    ("GET", "/api/screener/library/watch-lists"): "member",
    ("POST", "/api/screener/library/confluence"): "trader",
    ("POST", "/api/screener/library/watch-trigger"): "trader",
    ("GET", "/api/screener/intraday"): "member",
    ("GET", "/api/screener/vsa"): "member",                     # M99 P3: the volume spread scanners' texts and settings (read-only)
    ("GET", "/api/screener/wyckoff"): "member",                 # M99 P4: the Wyckoff scanners' texts and settings (read-only)
    ("GET", "/api/screener/supply-demand"): "member",
    ("GET", "/api/screener/fib-ew"): "member",
    ("GET", "/api/screener/pa"): "member",
    ("GET", "/api/screener/legends"): "member",
    ("GET", "/api/screener/legends/{card_id}"): "member",
    ("GET", "/api/screener/registry"): "member",
    ("POST", "/api/screener/run"): "trader",
    # M91: a watchlist's Screen - the caller's own saved screens only (created by him; another member's or organisation's is a
    # 404), his own list choices, his own bars (M86); the check and the overlay run like /run (trader, the run limit)
    ("GET", "/api/screener/watchlist-screen/screens"): "member: the caller's own saved screens only (tenant and creator)",
    ("GET", "/api/screener/watchlist-screen/settings"): "member: the caller's own list choices only (tenant and user)",
    ("PUT", "/api/screener/watchlist-screen/settings/{list_key}"): S_OWN_PREFS,
    ("POST", "/api/screener/watchlist-screen/check"): "trader",
    ("POST", "/api/screener/watchlist-screen/saved"): "trader",
    ("POST", "/api/screener/watchlist-screen/overlay"): "trader",
    ("POST", "/api/screener/history/asof"): "trader",        # N3 S6a: shared lake bars; the caller's own screens only
    ("POST", "/api/screener/history/fitness"): "trader",     # N3 S6a: writes one trial to the caller's organisation's ledger
    ("POST", "/api/screener/history/backtest"): "trader",    # N3 S6b: a simulation; writes one trial to the ledger
    ("GET", "/api/screener/venues"): "member",               # N3 S8c: the venue matrix (reference data)
    ("POST", "/api/screener/copilot/nl"): "trader",          # N3 S9: a ScreenQL draft from plain language; stores nothing
    ("POST", "/api/screener/copilot/idea"): "trader",        # handover 11j: a ScreenQL draft from an idea, registry rules only; stores nothing
    ("GET", "/api/screener/rankings"): "member",             # N3 S7a: the platform systems and the organisation's own
    ("POST", "/api/screener/rankings"): "trader",
    ("PUT", "/api/screener/rankings/{system_id}"): "trader",
    ("POST", "/api/screener/rankings/{system_id}/archive"): "trader",
    ("POST", "/api/screener/rankings/run"): "trader",         # N3 S7a: bars through the caller's organisation / own session
    ("GET", "/api/screener/runs"): ("member: FN2-i - the caller's own past screener runs only (tenant and user); a screen_id "
                                    "that is not the organisation's answers 404"),
    ("GET", "/api/screener/runs/{run_id}"): "member",
    ("GET", "/api/screener/screens"): "member",
    ("POST", "/api/screener/screens"): "trader",
    ("PUT", "/api/screener/screens/{screen_id}"): "trader",
    ("POST", "/api/screener/screens/{screen_id}/archive"): "trader",
    ("GET", "/api/screener/screens/{screen_id}/versions"): "member",               # LAB-18 (AMW-7): the organisation's own screens
    ("GET", "/api/screener/screens/{screen_id}/versions/{version}"): "member",
    ("POST", "/api/screener/screens/{screen_id}/versions/import"): "trader",       # LAB-18: the one upload of a device's history
    ("GET", "/api/screener/taxonomy"): "member",
    ("GET", "/api/screener/universes"): "member",            # owner 23 Oct: shared system lists + the org's batch plan
    ("GET", "/api/screener/universes/{key}"): "member",      # one shared system list's NSE symbols (reference data)
    ("POST", "/api/screener/validate"): S_COMPUTE,
    ("POST", "/api/screener/stages"): S_COMPUTE,
    ("GET", "/api/screener/etf"): "member",
    # handover 11c-1 (flag strategy_lab_pine): the Pine subset - translation computes over the body; a run is a screener run
    ("GET", "/api/lab/pine/templates"): "member",
    ("POST", "/api/lab/pine/translate"): S_COMPUTE,
    ("POST", "/api/lab/pine/run"): "trader",
    # strategy templates step 2 (flag strategy_templates): the built-in template cards, and the trading bot form's pre-fill
    ("GET", "/api/strategy-templates"): "member",
    ("POST", "/api/strategy-templates/{template_id}/adopt"): S_COMPUTE,
    ("GET", "/api/strategy-templates/{template_id}/how-it-works"): "member",
    ("GET", "/api/strategy-templates/{template_id}/scanner"): "member",          # TPL-SCR-2 Step 5
    ("GET", "/api/strategy-templates/screen-cards"): "member",                    # TPL-SCR-2 Step 5
    ("POST", "/api/strategy-templates/{template_id}/overlay"): "trader",
    # idea library slice 1 (flag idea_library): read-only method cards, the same content for every organisation
    ("GET", "/api/ideas"): "member",
    ("GET", "/api/ideas/{idea_id}"): "member",
    ("GET", "/api/signal-history"): "member",
    ("GET", "/api/signals/feed"): ("member: the caller's own signals only - their own and organisation-wide proposals, their own "
                                    "scan rules, intents, fills and generated signals (tenant and user; UI2-3)"),
    # Signals day one: the caller's own watch (an internal user_prefs row, tenant and user) and the shared daily history
    ("GET", "/api/signals/day-one"): "member: the caller's own adopted watch (tenant and user); the shared daily history",
    ("POST", "/api/signals/day-one/adopt"): "trader",
    ("POST", "/api/signals/day-one/refresh"): "trader",
    ("DELETE", "/api/signals/day-one"): "trader",
    ("GET", "/api/status"): P_STATUS_PAGE,
    ("GET", "/api/status/sessions"): ("public: AUD-T8 uptime per market session from the worker's own samples, the SLO targets and "
                                      "the degradation notice - platform-wide only, no user, organisation or price (rate limited)"),
    ("GET", "/api/strategies"): P_STRATEGY_CATALOGUE,
    ("GET", "/api/strategies/{strategy_id}"): P_STRATEGY_CATALOGUE,
    ("POST", "/api/strategies/{strategy_id}/chart-run"): S_STRATEGY_RUN,
    ("GET", "/api/strategies/v2/chart-list"): "member",
    ("GET", "/api/strategies/v2/blocks"): "member",
    ("POST", "/api/strategies/v2/check"): "self: SFC P5 - compiles the strategy in the request and lists its problems; stores nothing",
    ("POST", "/api/strategies/v2"): "trader",
    ("GET", "/api/strategies/v2/{record_id:int}"): "member",
    ("PUT", "/api/strategies/v2/{record_id:int}"): "trader",
    ("DELETE", "/api/strategies/v2/{record_id:int}"): "trader",
    ("POST", "/api/strategies/v2/plot"): ("self: SFC P1 - draws the caller's OWN saved strategy (404 for anyone else's) on bars read as "
                                         "his bot reads them (his own store and broker session); stores nothing, orders nothing"),
    ("POST", "/api/strategies/{strategy_id}/paper-execute"): "trader",
    ("POST", "/api/strategies/{strategy_id}/signal"): S_STRATEGY_RUN,
    ("POST", "/api/strategies/{strategy_id}/signal/enrich"): S_STRATEGY_RUN,
    ("POST", "/api/support-resistance/zones"): S_COMPUTE,
    ("GET", "/api/system/encryption"): "admin",
    ("GET", "/api/system/features"): "member",
    ("GET", "/api/system/health"): P_HEALTH,
    ("GET", "/api/system/health/deep"): P_HEALTH,
    ("GET", "/api/system/health/dependencies"): P_HEALTH,
    ("GET", "/api/system/health/live"): P_HEALTH,
    ("GET", "/api/system/health/ready"): P_HEALTH,
    ("GET", "/api/system/ready"): P_HEALTH,
    ("GET", "/api/system/status"): P_HEALTH,
    ("GET", "/api/system/worker-status"): "member",
    ("GET", "/api/tax/report"): M_OWN_TAX,
    ("GET", "/api/tax/report.csv"): M_OWN_TAX,
    ("GET", "/api/tax/years"): M_OWN_TAX,
    ("GET", "/api/team/invites"): "owner",
    ("POST", "/api/team/invites"): "owner",
    ("DELETE", "/api/team/invites/{invite_id}"): "owner",
    ("GET", "/api/team/members"): "member",
    ("GET", "/api/team/members/me/trading-status"): "member",
    ("DELETE", "/api/team/members/{member_id}"): "owner",
    ("PATCH", "/api/team/members/{member_id}"): "owner",
    ("POST", "/api/team/members/{member_id}/erase"): "owner",
    ("POST", "/api/team/members/{member_id}/logout-all"): "owner",
    ("POST", "/api/team/members/{member_id}/reactivate"): "owner",
    ("POST", "/api/team/members/{member_id}/reset-link"): "owner",
    ("GET", "/api/team/members/{member_id}/scopes"): "member",
    ("PUT", "/api/team/members/{member_id}/scopes"): "owner",
    ("POST", "/api/team/members/{member_id}/trading-disable"): "owner",
    ("POST", "/api/team/members/{member_id}/trading-enable"): "owner",
    ("POST", "/api/team/members/{member_id}/verify-email"): "admin",
    ("GET", "/api/team/tenant"): "member",
    ("PATCH", "/api/team/tenant"): "owner",
    ("PUT", "/api/telegram/inbound"): "owner",
    ("POST", "/api/telegram/inbound/register"): "owner",
    ("GET", "/api/telegram/inbound/status"): "member",
    ("POST", "/api/telegram/webhook/{webhook_token}"): P_TELEGRAM_WEBHOOK,
    ("GET", "/api/trades"): "member",
    ("GET", "/api/trades/counts"): "member",                  # ORD-RANGE: fill counts for an IST date range (tenant, as /trades)
    ("GET", "/api/trades/cost-meter"): "member: the caller's own closed trades only (tenant and user), charges against gross P&L",
    ("PATCH", "/api/trades/{trade_id}/journal"): "trader",
    # AMW-2 (flag watchlists): the caller's own named watchlists (tenant and user)
    ("GET", "/api/watchlists"): "member: the caller's own watchlists only (tenant and user, BT1b)",
    ("POST", "/api/watchlists"): S_OWN_WATCHLISTS,
    ("PUT", "/api/watchlists/order"): S_OWN_WATCHLISTS,
    ("PUT", "/api/watchlists/{watchlist_id}"): S_OWN_WATCHLISTS,
    ("DELETE", "/api/watchlists/{watchlist_id}"): S_OWN_WATCHLISTS,
    # WL1 (handover item 4): the read-only system lists (platform reference data, no tenant rows) and copying one
    ("GET", "/api/watchlists/system"): "member: the shared read-only system lists (indices, index stocks, sectors, F&O); no tenant rows",
    ("GET", "/api/watchlists/system/{key}"): "member: one shared read-only system list; no tenant rows",
    ("PUT", "/api/watchlists/system/{key}"): "self: always refused (403) - system lists are read-only; nothing is written",
    ("DELETE", "/api/watchlists/system/{key}"): "self: always refused (403) - system lists are read-only; nothing is written",
    ("POST", "/api/watchlists/system/{key}/copy"): S_OWN_WATCHLISTS,
    # B2b: the owner's read-only probe of the broker's option chain spot (numbers only) - SUPER_ADMIN + two-factor.
    ("GET", "/api/admin/option-chain/probe-chain"): "admin",
    ("GET", "/api/admin/system-watchlists"): "admin",
    ("POST", "/api/admin/system-watchlists/refresh"): "admin",
    ("GET", "/api/webhooks/tradingview/token"): "member",
    ("POST", "/api/webhooks/tradingview/token/rotate"): "owner",
    ("POST", "/api/webhooks/tradingview/{webhook_token}"): P_TV_WEBHOOK,
    # Runner S3 (app/runner_link): the user's own runners; and the runner's own calls, which carry no login.
    ("POST", "/api/runner/pairing-codes"): "trader",
    ("GET", "/api/runner/devices"): "member",
    ("POST", "/api/runner/devices/{device_id}/revoke"): "trader",
    ("GET", "/api/runner/devices/{device_id}/mirror"): "member",
    ("POST", "/api/runner/pair"): ("public: a new runner pairs itself - the user's one-time pairing code (hashed, short expiry, "
                                   "single use) and a proof signature by the device's own key are the credential; rate-limited"),
    ("POST", "/api/runner/device/heartbeat"): ("public: the runner's heartbeat - the device's Ed25519 signature over the request "
                                               "(replay window, newer than its last) is the credential; it reaches only that device's row"),
    ("POST", "/api/runner/device/mirror"): ("public: the runner's read-only mirror upload - signed by the device like the "
                                            "heartbeat; rows are written under that device's own user only"),
    # Runner S4: his own kill switch button for his own runner; the runner's signed reads of his own rules / reference data.
    ("POST", "/api/runner/devices/{device_id}/kill-switch"): "trader",
    # AMW-BOT B6 (app/amw_bot/routes.py): the AMW A1 bot page - any member reads; the organisation's OWNER sets the bot.
    ("GET", "/api/amw-a1-bot"): "member",
    ("PUT", "/api/amw-a1-bot/settings"): "owner",
    # Vision auto-trade settings card (AT-Q6): only the platform owner gets them (others read "not available"); LIVE needs
    # a fresh authenticator check.
    ("GET", "/api/amw-a1-bot/vision-auto"): "member",
    ("PUT", "/api/amw-a1-bot/vision-auto"): "owner",
    ("GET", "/api/amw-a1-bot/vision-engine"): "member",    # AMW-CC: the platform owner's org only (403 otherwise)
    ("PUT", "/api/amw-a1-bot/vision-engine"): "owner",
    ("GET", "/api/runner/device/rules"): ("public: the runner pulls its user's own saved rules - signed by the device like "
                                          "the heartbeat; only that device's own user's strategies, deployments and settings"),
    ("GET", "/api/runner/device/reference"): ("public: the runner pulls the F&O ban list and its user's own symbols' contracts - "
                                              "signed by the device like the heartbeat"),
}
