OWNER ORDER (14 Dec): sign-up / access - audit result and the system to build. Owner report: "the Sign up button is not
visible - how will a new user get in?"

AUDIT (ATP main, code read today; live values not read - report them in Step 0)
| # | What exists | Fault |
|---|---|---|
| S1 | "Create an account" shows only while the platform flag `self_signup` is ON (GET /api/auth/sign-up-open); the flag catalog says "off for the invite-only beta". | With it OFF a new visitor sees no sign-up at all - only "Sign in" and a small "Ask for an invite" link. |
| S2 | "Ask for an invite" (POST /api/auth/invite-request) stores the request; Admin > Invite requests can mark it invited / dismissed. "Nothing here sends an e-mail." | Dead end: marking "invited" does nothing; the visitor never hears back. |
| S3 | Beta invite codes (`beta_cohort_gate`) are redeemed only inside self sign-up, which is refused while `self_signup` is OFF. | A beta code cannot be used in the invite-only beta it was made for. |
| S4 | Team invites (app/team) add the person to the INVITER's organisation. | Not a way to admit a new customer (they need their own organisation). |
| S5 | "Continue with Google" is on top of Sign in; for an unknown e-mail with `self_signup` OFF the server refuses. Front door "Start in 3 steps" says step 1 "Continue with Google". | A new visitor is told to use Google and is then refused. |
| S6 | Verification / reset mails go through PLATFORM_SMTP_HOST; without it they are only logged (readiness page warns). | Unknown live state; if unset, no mail reaches anyone. |
| S7 | CAPTCHA exists only for login after failures. | /register and /invite-request have rate limits but no CAPTCHA - open sign-up invites bot accounts. |
Login, forgot / reset password, two-factor, sessions, legal acceptance, the closed-beta cohort cap: exist and are kept.

Research (R-12): the common closed-beta pattern is a waitlist that replaces the sign-up form; the admin approves or denies
each entry; approval sends an invitation e-mail with a link to finish sign-up; denial does not notify (WorkOS AuthKit Waitlist
docs). Invitation links expire and work once (Postmark invitation-email guide).

BUILD (behind `ui_v2` as usual; one access setting replaces the guesswork)
1. Platform setting "Who can create an account" (Admin > Platform, SUPER_ADMIN + two-factor, audited), three values:
   Closed (request access, admin approves) | Code (a beta invite code) | Open (anyone). It drives `self_signup` /
   `beta_cohort_gate` (keep the flags as the storage; no second source of truth). Default = the current live state.
2. The sign-in card ALWAYS shows "Create account" (same weight as "Sign in" link). What it opens follows the setting:
   Open -> the existing form; Code -> the form with the invite-code field required; Closed -> "Request access"
   (e-mail, name, optional note - the existing invite-request store), with the line "We will e-mail you an invite link".
3. Request received: e-mail "request received" (first time per address only; same no-enumeration answer as now).
4. Admin > Invite requests: Approve -> creates a single-use invitation bound to that e-mail (expiry = admin setting, default
   7 days), e-mails the link and shows "Copy link" (for WhatsApp when mail is down); the link opens "Create your account"
   with the e-mail fixed, and creates the person's OWN new organisation (the existing self_signup_account path), allowed
   whatever the setting is. Deny -> no e-mail. Resend / revoke on a pending invitation. All audited.
5. Beta codes (S3): a valid code is itself an invitation - accepted in Closed and Code modes.
6. Google / Facebook (S5): unknown e-mail -> Open: create (as now); Code: ask for the code; Closed: an approved invitation
   for that e-mail lets it finish, else the "Request access" form opens with the e-mail filled - never a bare refusal.
   Front-door step 1 text follows the setting ("Request access" / "Create an account").
7. CAPTCHA (S7): the existing Turnstile / hCaptcha hook on Create account and Request access (when configured).
8. Mail (S6): Step 0 reports whether PLATFORM_SMTP_HOST is set live; approval e-mails go through it; without it the admin
   sees "mail not set up - copy the link" (never a silent failure).

Step 0 (no code): report the live values (self_signup, beta_cohort_gate, ui_v2, Google / Facebook configured, SMTP set,
EMAIL_VERIFICATION_REQUIRED, CAPTCHA configured), confirm / correct S1-S7, send the screen layout for the three modes.
Wait for the owner's APPROVED.
Tests: each mode end to end (form, code, request -> approve -> link -> own new organisation -> verified sign-in); link
single-use + expiry; deny sends nothing; Google in each mode; no-enumeration answers; CAPTCHA required when configured;
cohort cap still enforced; team invites unchanged.
Proof: phone 360 px + desktop screenshots of the sign-in card in each mode, the request form, the admin approve screen, the
received e-mail, and a new account created from the link.
