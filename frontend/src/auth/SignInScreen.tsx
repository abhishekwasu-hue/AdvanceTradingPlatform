import { Eye, EyeOff, TriangleAlert } from "lucide-react";
import { useEffect, useId, useState, type FormEvent, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router";
import { api, signUpModeOf, type SignUpAccess } from "../api/client";
import { ApiError, friendlyError } from "../api/errors";
import { ThemeToggle } from "../components/AppearanceCard";
import { LogoMark } from "../components/Logo";
import { Button } from "../components/primitives";
import LegalConsentField from "../legal/LegalConsentField";
import { acceptanceFor, type LegalSummary } from "../legal/legal";
import { ROLE_LABELS, type InviteInfo } from "../types";
import { useAuth } from "./AuthContext";
import { FRONT_BUNDLES, FrontDoorDetails, FrontHeadline, LanguageSwitch, useFrontDoorData, useFrontLang } from "./FrontDoor";
import { SubTabs } from "../ui/SubTabs";
import CaptchaWidget from "./CaptchaWidget";
import MailOffHelp from "./MailOffHelp";
import { InviteRequestSlot, RequestAccessForm } from "./InviteRequest";
import { OrUseEmail, SignInOptionsList, brokerOptions, useSignInProviders } from "./SocialButtons";
import { takeSocialReturn } from "./social";
import type { SocialPendingInfo } from "./socialTypes";
import StatusLink from "../status/StatusLink";
import SiteLinks from "../site/SiteLinks";
import LookInsideLink from "../lookInside/LookInsideLink";
import { COPYRIGHT_LINE } from "../site/company";
import LegalLinks from "../legal/LegalLinks";

/**
 * UX1 (audit P01, problem 2): the sign-in screen a signed-out visitor gets at any address (App.tsx SignInGate) - the
 * brand, one card, nothing else: no sidebar, no phone bar, no data. The same card handles every way in:
 * - sign in (email, password, "Forgot password?"), then the two-factor step when the account has one;
 * - "Create an account" - shown only while the platform accepts new accounts (flag `self_signup`, read without a
 *   login from /auth/sign-up-open; closed while that read has not answered);
 * - a team invite link (`?invite=`), a password reset link (`?reset=`) and an e-mail verification link (`?verify=`).
 * Every field has a label tied to it; a failed attempt shows one plain line above the button.
 * GS-1 (#336, Google sign-in): "Continue with Google" under the primary button in "signin" mode - it renders nothing
 * until the server says Google sign-in is set up; back from Google, the two-factor step or the reason it did not work.
 * M73 SL-1 / SL-5 (behind the platform `ui_v2` switch, read from /auth/providers): the provider buttons ("Continue
 * with Google" / "Continue with Facebook", only those the server lists) at the TOP of Sign in, Create account and Join
 * team, then "or use email"; 48 px controls; no intro paragraph on Sign in / Create account. Without `ui_v2` the page
 * is exactly GS-1's. Either way, back from a provider: the two-factor step, "link" (an account uses this e-mail -
 * its password confirms) or "complete" (finish a new account: an e-mail, the beta code, the terms).
 * M95 F2 / F4 / F5 (the front door, docs/design/M95_FRONT_DOOR.md): in "Sign in" mode the same card sits inside the
 * front door (FrontDoor.tsx): one line saying what the app is, the language switch, then - under the card on a phone,
 * beside it on a desktop - the benefit cards, "Start in 3 steps", the trust lines and the FAQ. The provider buttons
 * (the large "Continue with Google", only when the server lists Google) are on top of Sign in with or without `ui_v2`,
 * email below them. Every other mode (invite, reset, verify, two-factor ...) keeps the single card.
 * Sign-up access order (docs/owner-orders/ATP_ORDER_SIGNUP.md), behind `ui_v2`: the card's top is ALWAYS a two-tab
 * switch "Sign in" | "Create account" (same weight, above the fold on a phone - before it, "Create an account" was a
 * small link under the Sign in button, below the first screen on a 360 px phone). What the second tab opens follows the
 * server's access setting (/auth/sign-up-open `mode`): Open -> the form; Code -> the form with the invite code
 * required; Closed -> "Request access" (e-mail, name, note; "Have an invite code?" opens the form with the code). An
 * admin-approved invite link (`?signup_invite=`) opens "Create your account" with the e-mail fixed.
 */
export type SignInMode = "signin" | "register" | "invite" | "forgot" | "reset" | "mfa" | "link" | "complete" | "confirm"
  | "request" | "signupInvite";

const HEADINGS: Record<SignInMode, string> = {
  signin: "Sign in", register: "Create your account", invite: "Join your team", forgot: "Forgot your password?",
  reset: "Choose a new password", mfa: "Two-factor check", link: "Link your account", complete: "Finish creating your account",
  confirm: "Create your account", request: "Request access", signupInvite: "Create your account",
};
const ACTIONS: Record<SignInMode, string> = {
  signin: "Sign in", register: "Create account", invite: "Join team", forgot: "Send reset link", reset: "Set new password",
  mfa: "Verify", link: "Link and sign in", complete: "Create account", confirm: "Create my account",
  request: "Request access", signupInvite: "Create account",
};

const inputClass = "w-full rounded-control border border-border bg-surface-2 px-space-3 text-t14 text-fg "
  + "placeholder:text-fg-muted focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/40 read-only:text-fg-muted";

function Field({ id, label, children, hint }: { id: string; label: string; children: ReactNode; hint?: string }) {
  return (
    <div className="space-y-space-1">
      <label htmlFor={id} className="block text-t14 font-medium text-fg">{label}</label>
      {children}
      {hint && <p id={`${id}-hint`} className="text-t12 text-fg-muted">{hint}</p>}
    </div>
  );
}

function PasswordInput({ id, value, onChange, autoComplete, minLength, describedBy, tall = false }: {
  id: string; value: string; onChange: (v: string) => void; autoComplete: string; minLength: number; describedBy?: string;
  tall?: boolean;
}) {
  const [shown, setShown] = useState(false);
  return (
    <div className="relative">
      <input id={id} type={shown ? "text" : "password"} required minLength={minLength} autoComplete={autoComplete}
        aria-describedby={describedBy} className={`${inputClass} ${tall ? "h-12" : "h-11"} pr-12`} value={value} onChange={(e) => onChange(e.target.value)} />
      <button type="button" onClick={() => setShown((s) => !s)} aria-label={shown ? "Hide password" : "Show password"}
        aria-pressed={shown} aria-controls={id}
        className={`absolute right-0 top-0 flex ${tall ? "h-12 w-12" : "h-11 w-11"} items-center justify-center rounded-control text-fg-muted hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand`}>
        {shown ? <EyeOff size={18} aria-hidden /> : <Eye size={18} aria-hidden />}
      </button>
    </div>
  );
}

const linkClass = "text-t14 font-medium text-brand hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand rounded-control";

/** `initial`: the first access answer and mode (a story or a server-rendered test; the page itself passes nothing). */
export default function SignInScreen({ initial }: { initial?: { access?: SignUpAccess; mode?: SignInMode } } = {}) {
  const { login, completeMfaLogin, register, acceptInvite, acceptSignupInvitation, resetPassword, socialConfirmLink, socialComplete, socialVerify } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const ids = { email: useId(), password: useId(), code: useId(), beta: useId(), error: useId() };
  const [mode, setMode] = useState<SignInMode>(initial?.mode ?? "signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [mfaToken, setMfaToken] = useState<string | null>(null);
  const [mfaCode, setMfaCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [access, setAccess] = useState<SignUpAccess | null>(initial?.access ?? null);
  const signUpOpen = access?.open === true;
  const signUpMode = signUpModeOf(access);
  // Live mail not set up (the server says so): no screen promises an e-mail that cannot arrive (ui_v2).
  const [captchaToken, setCaptchaToken] = useState<string | null>(null);
  // CAPTCHA order: a token is single use - after every attempt the widget starts again (a new key) for a new one.
  const [captchaRound, setCaptchaRound] = useState(0);
  // Sign in asks for the check only after the server said so (the existing after-failures rule: 403 captcha_required).
  const [loginCaptcha, setLoginCaptcha] = useState(false);
  // Sign-up access order: an admin-approved invite link (`?signup_invite=`).
  const [signupToken, setSignupToken] = useState<string | null>(null);
  const [signupInfo, setSignupInfo] = useState<{ valid: boolean; email: string | null; reason: string | null } | null>(null);
  const [requestEmail, setRequestEmail] = useState("");
  const [inviteToken, setInviteToken] = useState<string | null>(null);
  const [invite, setInvite] = useState<InviteInfo | null>(null);
  const [resetToken, setResetToken] = useState<string | null>(null);
  const [resetHint, setResetHint] = useState<{ email_hint: string; valid: boolean; reason: string | null; linked?: string[] } | null>(null);
  const [mailedTo, setMailedTo] = useState<string | null>(null);   // M73: the finish step's confirmation link went here
  // PW6: the closed-beta invite code - the field opens when the server asks for one (or the visitor says they have one).
  const [betaCode, setBetaCode] = useState("");
  const [betaField, setBetaField] = useState(false);
  // Z10-f: the legal documents' current versions, accepted with the account (only while the server publishes them).
  const [legalDocs, setLegalDocs] = useState<LegalSummary[] | null>(null);
  const [legalAccepted, setLegalAccepted] = useState(false);
  // M73: the provider buttons and the signed-out layout switch; a pending provider step (link / complete).
  const { providers, v2 } = useSignInProviders();
  const [pendingToken, setPendingToken] = useState<string | null>(null);
  const [pendingInfo, setPendingInfo] = useState<SocialPendingInfo | null>(null);
  // M95: the front door around the "Sign in" card (its strings in the visitor's language; the form stays English).
  const frontDoor = mode === "signin";
  const [lang, setLang] = useFrontLang();
  const ft = FRONT_BUNDLES[lang];
  const { brokers, videoUrl } = useFrontDoorData(frontDoor);
  const needsLegal = mode === "register" || mode === "invite" || mode === "signupInvite" || (mode === "complete" && pendingInfo?.legal === true);

  useEffect(() => {
    api.signUpOpen().then(setAccess).catch(() => setAccess({ open: false, mode: "closed" }));
  }, []);

  useEffect(() => {
    if (!needsLegal || legalDocs) return;
    api.legalDocuments().then((r) => setLegalDocs(r.documents)).catch(() => setLegalDocs(null));
  }, [needsLegal, legalDocs]);

  // The links the server e-mails land here with a token in the query. Read it once, then take it out of the address
  // through the router (so the page reached after signing in does not see it again).
  useEffect(() => {
    // GS-1 / M73: back from a provider - the authenticator step, a link or sign-up to finish, or why it did not work.
    const back = takeSocialReturn();
    if (back?.kind === "mfa") {
      setMfaToken(back.mfaToken);
      setMode("mfa");
      setNotice("Your sign-in was confirmed. Enter your authenticator code to finish.");
    } else if (back?.kind === "link" || back?.kind === "complete") {
      openPending(back.token, back.kind);
    } else if (back?.kind === "error" && back.code === "request_access") {
      // Sign-up access order item 6: Closed and no invitation for this e-mail - the request form, the e-mail filled.
      setRequestEmail(back.email ?? "");
      setMode("request");
      setNotice(back.message);
    } else if (back?.kind === "error") {
      setError(back.message);
    }
    const params = new URLSearchParams(location.search);
    const verify = params.get("verify");
    const reset = params.get("reset");
    const inviteParam = params.get("invite");
    const socialVerifyToken = params.get("social_verify");
    const signupInvite = params.get("signup_invite");
    if (!verify && !reset && !inviteParam && !socialVerifyToken && !signupInvite) return;
    for (const k of ["verify", "reset", "invite", "social_verify", "signup_invite"]) params.delete(k);
    const rest = params.toString();
    navigate({ pathname: location.pathname, search: rest ? `?${rest}` : "" }, { replace: true });
    if (socialVerifyToken) {
      // M73 review 4: the confirmation link only OPENS a page that says what will happen; the account is made when
      // the person presses "Create my account" (a mail scanner opening the link creates nothing).
      openConfirmFromLink(socialVerifyToken, {
        show: (t) => { setPendingToken(t); setMode("confirm"); },
        pending: api.socialPending, info: setPendingInfo, fail: (e) => setError(friendlyError(e)),
      });
    }
    if (verify) {
      api.verifyEmail(verify)
        .then((u) => setNotice(`${u.email} is verified. Sign in to continue.`))
        .catch((e) => setError(friendlyError(e)));
    }
    if (signupInvite) {
      setSignupToken(signupInvite);
      setMode("signupInvite");
      api.signupInvitationInfo(signupInvite)
        .then((info) => { setSignupInfo(info); if (info.email) setEmail(info.email); })
        .catch((e) => setError(friendlyError(e)));
    } else if (reset) {
      setResetToken(reset);
      setMode("reset");
      api.resetInfo(reset).then(setResetHint).catch((e) => setError(friendlyError(e)));
    } else if (inviteParam) {
      setInviteToken(inviteParam);
      setMode("invite");
      api.inviteInfo(inviteParam).then((info) => { setInvite(info); setEmail(info.email); }).catch((e) => setError(friendlyError(e)));
    }
  }, []);

  function openPending(token: string, next: "link" | "complete") {
    setPendingToken(token);
    setPendingInfo(null);
    setPassword("");
    setMfaCode("");
    setMode(next);
    api.socialPending(token)
      .then((info) => {
        setPendingInfo(info);
        if (info.email) setEmail(info.email);
        if (info.beta) setBetaField(true);
      })
      .catch((e) => setError(friendlyError(e)));
  }

  function switchTo(next: SignInMode) {
    setError(null);
    setCaptchaToken(null);
    setNotice(null);
    setMode(next);
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (mode === "signin") {
        const challenge = await login(email, password, captchaToken ?? undefined);
        if (challenge) { setMfaToken(challenge); setMode("mfa"); }
      } else if (mode === "mfa" && mfaToken) {
        await completeMfaLogin(mfaToken, mfaCode.replace(/\s+/g, ""));
      } else if (mode === "signupInvite" && signupToken && acceptSignupInvitation) {
        await acceptSignupInvitation(signupToken, password, legalDocs && legalAccepted ? acceptanceFor(legalDocs) : undefined);
      } else if (mode === "invite" && inviteToken) {
        await acceptInvite(inviteToken, password, legalDocs && legalAccepted ? acceptanceFor(legalDocs) : undefined);
      } else if (mode === "reset" && resetToken) {
        await resetPassword(resetToken, password);
      } else if (mode === "forgot") {
        setNotice((await api.forgotPassword(email, captchaToken ?? undefined)).detail);
      } else if (mode === "register") {
        await register(email, password, betaCode.trim() || undefined, legalDocs && legalAccepted ? acceptanceFor(legalDocs) : undefined,
          captchaToken ?? undefined);
      } else if (mode === "link" && pendingToken) {
        await socialConfirmLink(pendingToken, password, mfaCode.replace(/\s+/g, "") || undefined);
      } else if (mode === "confirm" && pendingToken) {
        await socialVerify(pendingToken);
      } else if (mode === "complete" && pendingToken) {
        const mailed = await socialComplete(pendingToken, {
          email: pendingInfo?.needs_email ? email : undefined, invite_code: betaCode.trim() || undefined,
          legal_acceptance: legalDocs && legalAccepted ? acceptanceFor(legalDocs) : undefined,
          ...(captchaToken ? { captcha_token: captchaToken } : {}),
        });
        if (mailed) {
          setMailedTo(mailed);
          setNotice(`We sent a link to ${mailed}. Open it to confirm your email and finish creating your account.`);
        }
      }
    } catch (err) {
      // M73 SL-2: the e-mail typed on the finish step is an account's - its password confirms the link.
      const link = mode === "complete" ? linkTokenFrom(err) : null;
      if (link) {
        openPending(link, "link");
        setNotice("An account already uses this email. Enter its password to link it.");
        return;
      }
      if (mode === "register" && err instanceof ApiError && /"code"\s*:\s*"beta_(invite|cohort)_/.test(err.body)) setBetaField(true);
      if (mode === "signin" && err instanceof ApiError && err.body.includes("captcha_required")) setLoginCaptcha(true);
      // Z10-f: a document changed while the form was open (or the list did not load) - load it again and ask again.
      if (err instanceof ApiError && (err.body.includes("legal_version_changed") || err.body.includes("legal_acceptance_required"))) {
        setLegalAccepted(false);
        setLegalDocs(null);
      }
      setError(friendlyError(err));
    } finally {
      if (captchaToken) { setCaptchaToken(null); setCaptchaRound((n) => n + 1); }
      setBusy(false);
    }
  }

  const intro = mode === "signin" ? "Welcome back. Sign in to your trading desk."
    : mode === "mfa" ? "Enter the 6-digit code from your authenticator app, or one of your backup codes."
    : mode === "forgot" ? "Enter the email you sign in with. We send you a link to choose a new password."
    : mode === "reset" ? (resetHint ? (resetHint.valid ? `For ${resetHint.email_hint}. You will be signed out on every other device.${resetHint.linked?.length ? ` This account also signs in with ${resetHint.linked.join(" and ")}.` : ""}` : resetHint.reason ?? "This link is no longer valid.") : "Checking your link…")
    : mode === "signupInvite" ? (signupInfo ? (signupInfo.valid ? `Your invite for ${signupInfo.email ?? ""}. Choose a password to create your account.` : signupInfo.reason ?? "This invite link is no longer valid.") : "Checking your invite link…")
    : mode === "request" ? (v2 && access?.mail === false ? "Tell us who you are. The team will send you an invite link." : "Tell us who you are. We will e-mail you an invite link.")
    : mode === "invite" ? (invite ? (invite.valid ? `You were invited to ${invite.tenant_name} as ${ROLE_LABELS[invite.role] ?? invite.role}. Choose a password to join.` : invite.reason ?? "This invitation is no longer valid.") : "Checking your invitation…")
    : mode === "link" ? (pendingInfo ? (pendingInfo.has_password === false
      ? `${pendingInfo.email ?? "This email"} has an account without a password. Use "Forgot password?" to set one, then sign in with ${pendingInfo.label} again.`
      : `${pendingInfo.email ?? "This email"} already has an account. Enter its password${pendingInfo.mfa ? " and authenticator code" : ""} to link ${pendingInfo.label} and sign in.`) : "Checking…")
    : mode === "confirm" ? (pendingInfo ? `Create an AiAlgoDesk account for ${pendingInfo.email ?? "this email"}. The ${pendingInfo.label} account you signed up with will sign in to it. If you did not ask for this, close this page - nothing is created.` : "Checking your link…")
    : mode === "complete" ? (pendingInfo ? (pendingInfo.needs_email ? `${pendingInfo.label} did not share an email. Enter yours - we send a link to confirm it.` : `Signing up with ${pendingInfo.label} as ${pendingInfo.email ?? ""}.`) : "Checking…")
    : "Start on paper first.";
  // CAPTCHA order item 3: the widget on Create account, Forgot password, the provider finish step, and Sign in after the
  // server asked for it - only while a site key is set up (ui_v2).
  const captchaStep = v2 && !!access?.captcha
    && (mode === "register" || mode === "forgot" || mode === "complete" || (mode === "signin" && loginCaptcha));
  const blocked = (needsLegal && legalDocs !== null && !legalAccepted)
    || (mode === "invite" && !(invite && invite.valid)) || (mode === "reset" && !(resetHint && resetHint.valid))
    || (mode === "signupInvite" && !(signupInfo && signupInfo.valid))
    || (v2 && access?.mail === false && mode === "complete" && pendingInfo?.needs_email === true)
    || (captchaStep && !captchaToken)
    || ((mode === "link" || mode === "complete" || mode === "confirm") && !pendingInfo) || (mode === "link" && pendingInfo?.has_password === false)
    || (mode === "complete" && mailedTo !== null);
  const newPassword = mode === "register" || mode === "invite" || mode === "reset" || mode === "signupInvite";
  // SL-5: under ui_v2, no intro paragraph where the heading says it all (Sign in, Create account).
  const showIntro = !(v2 && (mode === "signin" || mode === "register"));
  // Sign-up access order: the two-tab top of the card (ui_v2) on Sign in, Create account and Request access.
  const accessTabs = v2 && (mode === "signin" || mode === "register" || mode === "request");
  const mailOff = v2 && access?.mail === false;
  const mailOffStep = mailOff && (mode === "forgot" || (mode === "complete" && pendingInfo?.needs_email === true));
  const createMode: SignInMode = signUpMode === "closed" ? "request" : "register";
  // The invite code: required up front in Code mode, and on the form a Closed-mode visitor opens with "Have an invite code?".
  const codeRequired = v2 && mode === "register" && (signUpMode === "code" || signUpMode === "closed");
  const providerIntent = mode === "register" || mode === "request" ? "signup" : mode === "invite" ? "invite" : "signin";
  // M95 F2: on Sign in the provider list (the large "Continue with Google") is on top with or without ui_v2.
  const showProviders = providers.length > 0 && (mode === "signin" || (v2 && (mode === "register" || (mode === "invite" && !!invite?.valid))));
  // Sign-up access order: also on "Request access" (an approved invitation for the provider's e-mail finishes there).
  const showProviderList = showProviders || (providers.length > 0 && v2 && mode === "request");
  const controlH = v2 ? "h-12" : "h-11";      // the submit Button's own size (h-9) needs "!" to give way under v2

  const card = (
          <section aria-labelledby="sign-in-heading" className="rounded-panel border border-subtle bg-surface-1 p-space-5 shadow-card sm:p-space-6">
            {accessTabs && (
              <SubTabs label="Sign in or create an account" className="mb-space-4" data={{ "access-tabs": signUpMode }}
                value={mode === "signin" ? "signin" : "create"}
                onChange={(key) => { const next = key === "signin" ? "signin" : createMode; if (next !== mode) switchTo(next); }}
                items={[{ key: "signin", label: "Sign in" },
                  { key: "create", label: signUpMode === "closed" ? "Request access" : "Create account" }]} />
            )}
            <h1 id="sign-in-heading" className="text-t20 font-semibold text-fg">{HEADINGS[mode]}</h1>
            {showIntro && !mailOffStep && <p className="mt-space-1 text-t14 text-fg-muted">{intro}</p>}
            {showProviderList && (
              <div className="mt-space-5">
                <SignInOptionsList providers={providers} intent={providerIntent} invite={inviteToken}
                  extra={brokerOptions(providers, providerIntent, inviteToken)} />
                <OrUseEmail />
              </div>
            )}
            {mode === "request" ? (
              <div className={showProviderList ? "" : "mt-space-5"}>
                {notice && <p role="status" className="mb-space-3 text-t14 text-fg">{notice}</p>}
                <RequestAccessForm key={requestEmail} initialEmail={requestEmail} captcha={access?.captcha ?? null} mailOff={mailOff} />
                <div className="mt-space-3 text-center">
                  <button type="button" onClick={() => { setBetaField(true); switchTo("register"); }} className={linkClass} data-have-code>
                    Have an invite code?
                  </button>
                </div>
              </div>
            ) : mailOffStep ? (
              <div className="mt-space-5" data-mail-off-step={mode}>
                <MailOffHelp what={mode === "forgot" ? "Password reset" : "Confirming your e-mail"} help={access?.help} />
              </div>
            ) : (
            <form onSubmit={submit} className={`${showProviderList ? "" : "mt-space-5 "}space-y-space-4`} aria-describedby={error ? ids.error : undefined}>
              {mode === "mfa" && (
                <Field id={ids.code} label="Authenticator code">
                  <input id={ids.code} autoFocus required inputMode="numeric" autoComplete="one-time-code" placeholder="123 456"
                    className={`${inputClass} ${controlH} font-mono tracking-widest`} value={mfaCode} onChange={(e) => setMfaCode(e.target.value)} />
                </Field>
              )}
              {mode !== "reset" && mode !== "mfa" && mode !== "confirm" && (
                <Field id={ids.email} label="Email">
                  <input id={ids.email} type="email" required autoComplete="email" inputMode="email"
                    readOnly={mode === "invite" || mode === "signupInvite" || mode === "link" || (mode === "complete" && !pendingInfo?.needs_email)}
                    className={`${inputClass} ${controlH}`} value={email} onChange={(e) => setEmail(e.target.value)} />
                </Field>
              )}
              {mode !== "forgot" && mode !== "mfa" && mode !== "complete" && mode !== "confirm" && !(mode === "link" && pendingInfo?.has_password === false) && (
                <Field id={ids.password} label={mode === "reset" ? "New password" : "Password"}
                  hint={newPassword ? "At least 10 characters, not a common password." : undefined}>
                  <PasswordInput id={ids.password} value={password} onChange={setPassword}
                    autoComplete={newPassword ? "new-password" : "current-password"} minLength={newPassword ? 10 : 1}
                    describedBy={newPassword ? `${ids.password}-hint` : undefined} tall={v2} />
                </Field>
              )}
              {mode === "link" && pendingInfo && pendingInfo.mfa !== false && pendingInfo.has_password !== false && (
                <Field id={ids.code} label={pendingInfo.mfa ? "Authenticator code" : "Authenticator code (if two-factor is on)"}>
                  <input id={ids.code} required={pendingInfo.mfa === true} inputMode="numeric" autoComplete="one-time-code" placeholder="123 456"
                    className={`${inputClass} ${controlH} font-mono tracking-widest`} value={mfaCode} onChange={(e) => setMfaCode(e.target.value)} />
                </Field>
              )}
              {(mode === "signin" || mode === "link") && (
                <div className="-mt-space-2 flex justify-end">
                  <button type="button" onClick={() => switchTo("forgot")} className={linkClass}>Forgot password?</button>
                </div>
              )}
              {(mode === "register" || (mode === "complete" && pendingInfo?.beta)) && (betaField || codeRequired ? (
                <Field id={ids.beta} label={codeRequired ? "Invite code" : "Beta invite code"}>
                  <input id={ids.beta} autoComplete="off" spellCheck={false} maxLength={64} placeholder="XXXX-XXXX-XXXX-XXXX"
                    required={codeRequired} data-invite-code={codeRequired ? "required" : "optional"}
                    className={`${inputClass} ${controlH} font-mono uppercase tracking-wider`} value={betaCode} onChange={(e) => setBetaCode(e.target.value)} />
                </Field>
              ) : (
                <button type="button" onClick={() => setBetaField(true)} className="text-t14 text-fg-muted hover:text-fg hover:underline">
                  Have a beta invite code?
                </button>
              ))}
              {needsLegal && legalDocs && <LegalConsentField checked={legalAccepted} onChange={setLegalAccepted} />}
              {captchaStep && access?.captcha && <CaptchaWidget key={`${mode}-${captchaRound}`} config={access.captcha} onToken={setCaptchaToken} />}
              {notice && <p role="status" className="text-t14 text-up">{notice}</p>}
              {error && (
                <p id={ids.error} role="alert" className="flex items-start gap-space-2 rounded-control bg-warn-tint px-space-3 py-space-2 text-t14 text-fg">
                  <TriangleAlert size={16} aria-hidden className="mt-0.5 shrink-0 text-warn" />
                  <span>{error}</span>
                </p>
              )}
              <Button type="submit" variant="primary" loading={busy} disabled={blocked} className={`${v2 ? "!h-12" : "h-11"} w-full text-t14`}>
                {busy ? "Please wait…" : ACTIONS[mode]}
              </Button>
            </form>
            )}
            {!accessTabs && (
            <div className="mt-space-5 flex flex-wrap items-center justify-center gap-x-space-4 gap-y-space-2 border-t border-subtle pt-space-4 text-t14 text-fg-muted">
              {mode === "signin" ? (
                signUpOpen ? (
                  <span>New here? <button type="button" onClick={() => switchTo("register")} className={linkClass}>Create an account</button></span>
                ) : (
                  <InviteRequestSlot signUpOpen={signUpOpen} v2={v2} />
                )
              ) : (
                <button type="button" onClick={() => { setMfaToken(null); setMfaCode(""); setPendingToken(null); setPendingInfo(null); switchTo("signin"); }} className={linkClass}>
                  {mode === "register" ? "Already have an account? Sign in" : "Back to sign in"}
                </button>
              )}
            </div>
            )}
          </section>
  );
  const brand = frontDoor ? (
    <div className="flex flex-col items-center gap-space-3 text-center lg:items-start lg:text-left">
      <div className="flex flex-col items-center gap-space-3 lg:flex-row">
        <LogoMark size={48} />
        <p className="text-t20 font-bold tracking-wide text-fg">AiAlgoDesk</p>
      </div>
      <FrontHeadline t={ft} />
    </div>
  ) : (
    <div className="flex flex-col items-center gap-space-3 text-center">
      <LogoMark size={48} />
      <p className="text-t20 font-bold tracking-wide text-fg">AiAlgoDesk</p>
    </div>
  );
  const footer = (
    <>
      {/* M94 / M95 F6: the one footer sentence (English, exactly); the visitor's language under it */}
      <p className="text-center text-t12 text-fg-muted" data-front-footer>Information and education only, not investment advice.</p>
      {frontDoor && lang !== "en" && <p lang={lang} className="-mt-space-4 text-center text-t12 text-fg-muted">{ft.footer}</p>}
      <footer className="-mt-space-4 flex flex-col items-center gap-space-2 empty:hidden" data-sign-in-footer><StatusLink /><SiteLinks /><LegalLinks /><LookInsideLink /></footer>
      <p className="-mt-space-4 text-center text-t12 text-fg-muted" data-copyright>{COPYRIGHT_LINE}</p>
    </>
  );

  return (
    <div className="flex min-h-screen flex-col bg-surface text-fg" data-screen="sign-in" data-front-door={frontDoor ? "" : undefined}>
      <div className="flex items-center justify-end gap-space-2 px-space-4 pt-[max(var(--space-2),env(safe-area-inset-top))]">
        {frontDoor && <LanguageSwitch lang={lang} onChange={setLang} />}
        <ThemeToggle />
      </div>
      {frontDoor ? (
        <main className="flex flex-1 justify-center px-space-4 pb-space-10 pt-space-4">
          <div lang={lang} className="grid w-full max-w-[420px] grid-cols-1 content-start gap-space-6 lg:max-w-[1120px] lg:grid-cols-[minmax(0,1fr)_420px] lg:gap-x-space-10">
            <div className="lg:col-start-1 lg:row-start-1">{brand}</div>
            <div className="lg:sticky lg:top-space-4 lg:col-start-2 lg:row-span-2 lg:row-start-1 lg:self-start" lang="en">{card}</div>
            <div className="lg:col-start-1 lg:row-start-2">
              <FrontDoorDetails t={ft} googleOn={providers.some((p) => p.id === "google")} brokers={brokers} videoUrl={videoUrl}
                signUp={v2 && access ? signUpMode : null} />
            </div>
            <div className="flex flex-col gap-space-6 lg:col-span-2">{footer}</div>
          </div>
        </main>
      ) : (
        <main className="flex flex-1 items-start justify-center px-space-4 pb-space-10 pt-space-4 sm:items-center sm:pt-0">
          <div className="w-full max-w-[420px] space-y-space-6">
            {brand}
            {card}
            {footer}
          </div>
        </main>
      )}
    </div>
  );
}

/** M73: the link step a 409 `link_required` answer carries (the typed e-mail is an account's), or null. */
export function linkTokenFrom(err: unknown): string | null {
  if (!(err instanceof ApiError) || !err.body.includes("link_required")) return null;
  try {
    const detail = (JSON.parse(err.body) as { detail?: { code?: string; token?: unknown } }).detail;
    return detail?.code === "link_required" && typeof detail.token === "string" ? detail.token : null;
  } catch {
    return null;   // intentional: not JSON - an ordinary error, shown as such
  }
}

/**
 * M73 review 4: what opening a mailed confirmation link (`?social_verify=`) does - it shows the "Create my account"
 * page and reads what that button will do (/auth/social/pending, which creates nothing). It has no way to create the
 * account: only the button's submit sends /auth/social/verify.
 */
export function openConfirmFromLink(token: string, deps: {
  show: (token: string) => void; pending: (token: string) => Promise<SocialPendingInfo>;
  info: (info: SocialPendingInfo) => void; fail: (error: unknown) => void;
}): void {
  deps.show(token);
  deps.pending(token).then(deps.info).catch(deps.fail);
}
