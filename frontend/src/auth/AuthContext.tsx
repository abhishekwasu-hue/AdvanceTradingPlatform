import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { api, clearToken, setToken, tryRefresh } from "../api/client";
import { endView } from "../api/viewAs";
import { currentView } from "../api/viewState";
import type { UserResponse } from "../types";
import type { LegalAckBody } from "../legal/legal";
import { clearSignIn, markSignIn } from "../broker/signIn";
import { readSocialReturn } from "./social";

interface AuthState {
  user: UserResponse | null;
  loading: boolean;
  /** Resolves to a challenge token when the account needs a second factor; the caller then
   * calls `completeMfaLogin`. Resolves to null when the login is complete. */
  login: (email: string, password: string, captchaToken?: string) => Promise<string | null>;
  completeMfaLogin: (mfaToken: string, code: string) => Promise<void>;
  /** Z10-f: `legal` is {slug: {version, sha256}} of the legal documents accepted on the form. */
  register: (email: string, password: string, inviteCode?: string, legal?: Record<string, LegalAckBody>, captchaToken?: string) => Promise<void>;
  /** Sign-up access order: an admin-approved invite link creates the person's own new account. */
  acceptSignupInvitation?: (token: string, password: string, legal?: Record<string, LegalAckBody>) => Promise<void>;
  acceptInvite: (token: string, password: string, legal?: Record<string, LegalAckBody>) => Promise<void>;
  resetPassword: (token: string, password: string) => Promise<void>;
  /** M73 SL-2: a pending provider link confirmed with the account's password (and its two-factor code). */
  socialConfirmLink: (token: string, password: string, code?: string) => Promise<void>;
  /** M73 SL-3: a pending provider sign-up finished (an e-mail the provider did not give, the beta code, the terms). */
  /** Resolves to the address a confirmation link was mailed to (nobody is signed in yet), or null when signed in. */
  socialComplete: (token: string, body: { email?: string; invite_code?: string; legal_acceptance?: Record<string, LegalAckBody>; captcha_token?: string }) => Promise<string | null>;
  /** M73: the mailed confirmation link was opened - the account is made and signed in. */
  socialVerify: (token: string) => Promise<void>;
  logout: () => void;
  /** Re-reads /auth/me (after email verification, scope changes, ...). */
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserResponse | null>(null);
  const [loading, setLoading] = useState(true);
  // GS-1 / M73: back from a sign-in provider. Read during the first render, before any effect below can navigate (a
  // redirect would drop the fragment that carries the two-factor challenge); the address bar is cleaned at once.
  const [google] = useState(readSocialReturn);

  useEffect(() => {
    // P0.3 / S6: nothing survives a reload in memory; the HttpOnly refresh cookie (or a token an older build
    // left in storage) gets a fresh access token, then the profile. After Google sign-in the refresh cookie is already
    // set, and it counts as a real sign-in.
    tryRefresh()
      .then((ok) => (ok ? api.me().then((me) => {
        if (google?.kind === "signed_in") markSignIn(me.id, google.isNew);
        setUser(me);
      }) : undefined))
      .catch(() => clearToken())
      .finally(() => setLoading(false));
  }, []);

  // P2b: each real sign-in gets its own id (the broker prompt's "Later" lasts until the next one); a new account is
  // flagged so the shell opens the Broker page first.
  async function signedIn(isNew = false) {
    const me = await api.me();
    markSignIn(me.id, isNew);
    setUser(me);
  }

  async function login(email: string, password: string, captchaToken?: string): Promise<string | null> {
    const response = await api.login(email, password, captchaToken);
    if (response.mfa_required && response.mfa_token) return response.mfa_token;
    setToken(response.access_token, response.refresh_token);
    await signedIn();
    return null;
  }

  async function completeMfaLogin(mfaToken: string, code: string) {
    const response = await api.mfaVerifyLogin(mfaToken, code);
    setToken(response.access_token, response.refresh_token);
    await signedIn();
  }

  async function acceptInvite(token: string, password: string, legal?: Record<string, LegalAckBody>) {
    const response = await api.acceptInvite(token, password, legal);
    setToken(response.access_token, response.refresh_token);
    await signedIn();
  }

  async function refreshUser() {
    try {
      setUser(await api.me());
    } catch {
      // intentional: token gone - the next request handles it
    }
  }

  async function resetPassword(token: string, password: string) {
    const response = await api.resetPassword(token, password);
    setToken(response.access_token, response.refresh_token);
    await signedIn();
  }

  async function register(email: string, password: string, inviteCode?: string, legal?: Record<string, LegalAckBody>, captchaToken?: string) {
    const response = await api.register(email, password, inviteCode, legal, captchaToken);
    setToken(response.access_token, response.refresh_token);
    await signedIn(true);
  }

  async function acceptSignupInvitation(token: string, password: string, legal?: Record<string, LegalAckBody>) {
    const response = await api.acceptSignupInvitation(token, password, legal);
    setToken(response.access_token, response.refresh_token);
    await signedIn(true);
  }

  async function socialConfirmLink(token: string, password: string, code?: string) {
    const response = await api.socialConfirmLink(token, password, code);
    setToken(response.access_token, response.refresh_token);
    await signedIn();
  }

  async function socialComplete(token: string, body: { email?: string; invite_code?: string; legal_acceptance?: Record<string, LegalAckBody>; captcha_token?: string }) {
    const response = await api.socialComplete(token, body);
    if ("status" in response) return response.email;
    setToken(response.access_token, response.refresh_token);
    await signedIn(true);
    return null;
  }

  async function socialVerify(token: string) {
    const response = await api.socialVerify(token);
    setToken(response.access_token, response.refresh_token);
    await signedIn(true);
  }

  function logout() {
    // MO3-A1: "Sign out" during a read-only support view ends the view (the admin stays signed in; the banner's host
    // brings the admin back) - it never signs the person out.
    if (currentView()) { void endView(); return; }
    // Best effort server-side revoke; the local tokens are cleared regardless.
    api.logout().catch(() => {});  // intentional: best-effort server revoke; the local tokens are cleared regardless
    clearToken();
    clearSignIn();
    setUser(null);
  }

  return <AuthContext.Provider value={{ user, loading, login, completeMfaLogin, register, logout, acceptInvite, acceptSignupInvitation, resetPassword, socialConfirmLink, socialComplete, socialVerify, refreshUser }}>{children}</AuthContext.Provider>;
}

/** The sign-in state, or null outside an AuthProvider (a card rendered on its own: a story, a test). */
export function useOptionalAuth(): AuthState | null {
  return useContext(AuthContext);
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
