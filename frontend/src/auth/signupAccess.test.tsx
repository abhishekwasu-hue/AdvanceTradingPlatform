import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SignUpAccess } from "../api/client";
import { signUpModeOf } from "../api/client";
import { FRONT_EN, FRONT_HI, FRONT_MR } from "../i18n/frontDoor";
import { FrontDoorDetails } from "./FrontDoor";
import { parseSocialReturn } from "./social";
import type { SignInMode } from "./SignInScreen";

/**
 * Sign-up access order (docs/owner-orders/ATP_ORDER_SIGNUP.md): the sign-in card in the three modes under ui_v2 -
 * "Create account" always at the top at the same weight as "Sign in"; Open -> the form, Code -> the invite code
 * required, Closed -> "Request access"; the invite-link page; the front door's step 1; without ui_v2 unchanged.
 */
const state = vi.hoisted(() => ({ v2: true }));
vi.mock("./AuthContext", () => ({
  useAuth: () => ({ login: vi.fn(), completeMfaLogin: vi.fn(), register: vi.fn(), acceptInvite: vi.fn(), resetPassword: vi.fn() }),
}));
vi.mock("./SocialButtons", async (importOriginal) => {
  const real = await importOriginal<typeof import("./SocialButtons")>();
  return { ...real, useSignInProviders: () => ({ providers: [], v2: state.v2 }) };
});

import SignInScreen from "./SignInScreen";
import { RequestAccessForm } from "./InviteRequest";

const OPEN: SignUpAccess = { open: true, mode: "open", captcha: null };
const CODE: SignUpAccess = { open: true, mode: "code", captcha: null };
const CLOSED: SignUpAccess = { open: false, mode: "closed", captcha: null };
const card = (access: SignUpAccess | undefined, mode?: SignInMode) =>
  renderToStaticMarkup(<MemoryRouter><SignInScreen initial={{ access, mode }} /></MemoryRouter>);
const text = (markup: string) => markup.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

afterEach(() => { state.v2 = true; });

describe("the two tabs on top of the card (ui_v2)", () => {
  it.each([[OPEN, "Create account"], [CODE, "Create account"], [CLOSED, "Request access"]] as const)(
    "mode %o: Sign in and %s, same size, before the e-mail form", (access, label) => {
      const out = card(access);
      expect(out).toContain(`data-access-tabs="${access.mode}"`);
      const tabs = out.match(/<button[^>]*role="tab"[^>]*>[^<]*<\/button>/g) ?? [];
      expect(tabs.map((t) => t.replace(/<[^>]+>/g, ""))).toEqual(["Sign in", label]);
      const classes = tabs.map((t) => (t.match(/class="([^"]*)"/)?.[1] ?? "").replace(/bg-surface-1 text-fg shadow-card|text-fg-muted hover:text-fg/, ""));
      expect(classes[0]).toBe(classes[1]);                                     // the same weight: only the selected look differs
      expect(out.indexOf('role="tablist"')).toBeLessThan(out.indexOf("<form"));
    });

  it("Open: the second tab opens the form without a required code", () => {
    const out = card(OPEN, "register");
    expect(out).toContain(">Create your account</h1>");
    expect(out).not.toContain('data-invite-code="required"');
    expect(out).toContain("Have a beta invite code?");
  });

  it("Code: the invite code field is there up front and required", () => {
    const out = card(CODE, "register");
    expect(out).toMatch(/<input[^>]*required=""[^>]*data-invite-code="required"/);
    expect(text(out)).toContain("Invite code");
  });

  it("Closed: Request access - e-mail, name, optional note, the invite-link line, and 'Have an invite code?'", () => {
    const out = card(CLOSED, "request");
    expect(out).toContain(">Request access</h1>");
    expect(out).toContain('data-request-access="form"');
    for (const label of [">Email</label>", ">Name</label>", "(optional)"]) expect(out).toContain(label);
    expect(text(out)).toContain("We will e-mail you an invite link.");
    expect(out).toContain("data-have-code");
    expect(out).not.toContain('type="password"');
  });

  it("Closed with a code: the form with the code required (a valid code is itself an invitation)", () => {
    expect(card(CLOSED, "register")).toContain('data-invite-code="required"');
  });

  it("before the server answers, the second tab is still there (never hidden)", () => {
    expect(card(undefined)).toContain('role="tab"');
  });
});

describe("without ui_v2 the card is as before", () => {
  it("no tabs; the old footer link while sign-up is open", () => {
    state.v2 = false;
    const out = card(OPEN);
    expect(out).not.toContain('role="tablist"');
    expect(text(out)).toContain("New here? Create an account");
  });
});

describe("the invite link page", () => {
  it("the e-mail is fixed, a new password, Create account; no code field", () => {
    const out = card(CLOSED, "signupInvite");
    expect(out).toContain(">Create your account</h1>");
    expect(out).toMatch(/<input[^>]*type="email"[^>]*readonly=""/i);
    expect(out).toMatch(/autoComplete="new-password"/);
    expect(out).not.toContain("data-invite-code");
    expect(text(out)).toContain("Back to sign in");
  });
});

describe("the request form", () => {
  it("prefills the e-mail a provider gave, and shows the CAPTCHA box when the server asks for one", () => {
    const out = renderToStaticMarkup(<RequestAccessForm initialEmail="me@example.com" captcha={{ provider: "turnstile", site_key: "k" }} />);
    expect(out).toContain('value="me@example.com"');
    expect(out).toContain('data-captcha="turnstile"');
    expect(renderToStaticMarkup(<RequestAccessForm />)).not.toContain("data-captcha");
  });
});

describe("the access answer and the provider return", () => {
  it("reads the mode (an older server answers only open)", () => {
    expect(signUpModeOf({ open: true })).toBe("open");
    expect(signUpModeOf({ open: false })).toBe("closed");
    expect(signUpModeOf({ open: true, mode: "code" })).toBe("code");
    expect(signUpModeOf(null)).toBe("closed");
  });

  it("Google in Closed without an invitation: back to Request access with the e-mail", () => {
    const back = parseSocialReturn("?social_error=request_access&provider=google&request_email=me%40example.com", "");
    expect(back).toMatchObject({ kind: "error", code: "request_access", email: "me@example.com" });
  });
});

describe("the front door's step 1 follows the setting", () => {
  it.each([["closed", FRONT_EN.step1Request], ["code", FRONT_EN.step1Code], ["open", FRONT_EN.step1Create]] as const)("%s", (mode, line) => {
    const out = renderToStaticMarkup(<FrontDoorDetails t={FRONT_EN} googleOn brokers={null} videoUrl={null} signUp={mode} />);
    expect(out).toContain(line);
    expect(out).not.toContain(FRONT_EN.step1Google);
  });

  it("every language has the three lines", () => {
    for (const b of [FRONT_MR, FRONT_HI]) for (const k of ["step1Request", "step1Code", "step1Create"] as const) expect(b[k]).toBeTruthy();
  });
});
