OWNER ORDER (14 Dec): turn on CAPTCHA (sign-up stays Open, SIGNUP-Q2). Provider: Cloudflare Turnstile (free plan, up to 20
widgets; research R-14). Today: backend hook exists for LOGIN only (CAPTCHA_PROVIDER / CAPTCHA_SECRET /
LOGIN_CAPTCHA_AFTER_FAILURES); the frontend has no widget; the Caddyfile CSP (script-src 'self') blocks the widget script.

1. CSP (deploy/Caddyfile and Caddyfile.ip): add https://challenges.cloudflare.com to script-src and frame-src - nothing else
   (Turnstile's documented values). Separate small PR, as you proposed.
2. Config: CAPTCHA_SITE_KEY (public) served to the frontend by the existing public endpoint (/api/auth/providers or
   sign-up-open answer); CAPTCHA_SECRET stays server-only. Nothing in the repository; .env only.
3. Widget (one shared component, loads the script only when a site key is configured): on Create account, Request access,
   the social "complete" step, Forgot password, and on Sign in only after the existing failure count.
4. Server check (the existing siteverify helper, with the remote IP): required on POST /auth/register, /auth/invite-request,
   /auth/social/complete, /auth/password/forgot when configured; login keeps the after-failures rule. Token single use;
   a failed or missing token = 403 "captcha_required" with a plain message; a provider outage = refuse with a retry message
   (never silently skip).
5. Not configured = everything works exactly as today (tests both ways).
6. Owner steps (put in the deploy note): Cloudflare dashboard > Turnstile > Add widget for aialgodesk.tech (mode Managed)
   -> copy Site key and Secret key -> server .env: CAPTCHA_PROVIDER=turnstile, CAPTCHA_SITE_KEY=..., CAPTCHA_SECRET=...,
   LOGIN_CAPTCHA_AFTER_FAILURES=3 (setting; owner may change) -> restart.
Tests: each protected endpoint with valid / missing / bad token (Cloudflare's documented test keys), configured and not;
CSP header contains the two values. Proof: phone 360 px + desktop screenshots of Create account and Request access with the
widget, and a refused bot-style request.
