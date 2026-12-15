import { useCallback, useEffect, useState, type ReactNode } from "react";
import { request } from "../api/client";
import { friendlyError } from "../api/errors";
import { SkeletonRows } from "../components/primitives";
import { formatDateIST, formatTimeIST } from "../ui/format";
import { BUTTON, Panel, Pill } from "./AdminSectionsV2";

/**
 * M95 PR-3 (M95-Q3): Admin › Users & business › Invite requests - the "Ask for an invite" requests from the sign-in
 * screen while sign-up is closed, newest first. The admin sends the invite the usual way and marks the request invited,
 * or dismisses it. Nothing here sends an e-mail.
 *
 * Sign-up access order (docs/owner-orders/ATP_ORDER_SIGNUP.md): Approve creates a single-use invite link bound to the
 * request's e-mail, mails it and shows it with "Copy link" (the only way when mail is not set up: "Mail not set up -
 * copy the link"); Deny sends nothing. A pending invitation: Copy link (after Approve / New link), New link (a resend:
 * the old link stops working), Revoke. `SignupAccessPanel`: "Who can create an account" (Closed / Code / Open) and how
 * many days an invite link works.
 */

export type InviteRequestStatus = "new" | "invited" | "dismissed";
export interface InvitationSummary { id: number; state: "pending" | "used" | "revoked" | "expired"; expires_at: string; mailed: boolean }
export interface InviteRequestItem {
  id: number; email: string; note: string | null; status: InviteRequestStatus; created_at: string;
  handled_by: string | null; handled_at: string | null; name?: string | null; invitation?: InvitationSummary | null;
}
export type SignUpMode = "closed" | "code" | "open";
export interface SignupAccessView { mode: SignUpMode; invite_days: number; mail_ready: boolean; captcha_ready: boolean }
export interface ApproveAnswer { request: InviteRequestItem; link: string; mailed: boolean }
export interface InvitationIssued { id: number; email: string; state: string; expires_at: string; mailed: boolean; link: string | null }
export interface InviteRequestList { counts: Record<InviteRequestStatus, number>; requests: InviteRequestItem[] }

type Filter = InviteRequestStatus | "all";
const FILTERS: { id: Filter; label: string }[] = [
  { id: "new", label: "New" }, { id: "invited", label: "Invited" }, { id: "dismissed", label: "Dismissed" }, { id: "all", label: "All" },
];
const TONE = { new: "warn", invited: "ok", dismissed: "off" } as const;
const LABEL: Record<InviteRequestStatus, string> = { new: "New", invited: "Invited", dismissed: "Dismissed" };

export const inviteRequestsApi = {
  list: (filter: Filter) => request<InviteRequestList>(`/admin/invite-requests?status=${filter}`),
  mark: (id: number, status: "invited" | "dismissed") =>
    request<InviteRequestItem>(`/admin/invite-requests/${id}`, { method: "PATCH", body: JSON.stringify({ status }) }),
  approve: (id: number) => request<ApproveAnswer>(`/admin/invite-requests/${id}/approve`, { method: "POST" }),
  deny: (id: number) => request<InviteRequestItem>(`/admin/invite-requests/${id}/deny`, { method: "POST" }),
  resend: (invitationId: number) => request<InvitationIssued>(`/admin/signup-access/invitations/${invitationId}/resend`, { method: "POST" }),
  revoke: (invitationId: number) => request<InvitationIssued>(`/admin/signup-access/invitations/${invitationId}/revoke`, { method: "POST" }),
  access: () => request<SignupAccessView>("/admin/signup-access"),
  setAccess: (mode: SignUpMode, inviteDays: number) =>
    request<SignupAccessView>("/admin/signup-access", { method: "PUT", body: JSON.stringify({ mode, invite_days: inviteDays }) }),
};

const INVITE_TONE = { pending: "warn", used: "ok", revoked: "off", expired: "off" } as const;
const INVITE_LABEL = { pending: "Link sent", used: "Account created", revoked: "Link revoked", expired: "Link expired" } as const;

/** A fresh invite link (after Approve / New link): the link itself, "Copy link", and whether it was e-mailed. */
export function FreshLink({ link, mailed }: { link: string; mailed: boolean }) {
  const [copied, setCopied] = useState(false);
  return (
    <div data-fresh-link={mailed ? "mailed" : "copy"} className="mt-space-2 space-y-space-1 rounded-control border border-subtle bg-surface-2 p-space-2">
      {!mailed && <p className="font-medium text-warn" role="status">Mail not set up - copy the link and send it yourself (for example on WhatsApp).</p>}
      {mailed && <p className="text-up" role="status">Invite link e-mailed. You can also copy it.</p>}
      <div className="flex flex-wrap items-center gap-space-2">
        <code className="min-w-0 flex-1 break-all text-t12 text-fg">{link}</code>
        <button type="button" className={BUTTON} data-copy-link
          onClick={() => { navigator.clipboard?.writeText(link).then(() => setCopied(true), () => setCopied(false)); }}>
          {copied ? "Copied" : "Copy link"}
        </button>
      </div>
    </div>
  );
}

const when = (iso: string | null) => (iso ? `${formatDateIST(iso)} ${formatTimeIST(iso)}` : "-");

/** One request: the address, the status, the note, when it came (and who handled it); the two marks while it is new. */
export function InviteRequestRow({ r, busy, onMark, onApprove, onDeny, onResend, onRevoke, fresh }: {
  r: InviteRequestItem; busy: boolean; onMark: (status: "invited" | "dismissed") => void;
  /** Sign-up access order: with these the row offers Approve / Deny and the pending invitation's actions. */
  onApprove?: () => void; onDeny?: () => void; onResend?: () => void; onRevoke?: () => void; fresh?: ReactNode;
}) {
  const inv = r.invitation ?? null;
  return (
    <li data-invite-request-row={r.id} className="flex flex-col gap-space-2 py-space-2 sm:flex-row sm:items-start sm:justify-between">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-space-2">
          <span className="break-all font-medium text-fg">{r.email}</span>
          {r.name && <span className="text-fg-muted">{r.name}</span>}
          <Pill tone={TONE[r.status]}>{LABEL[r.status]}</Pill>
          {inv && <Pill tone={INVITE_TONE[inv.state]}>{INVITE_LABEL[inv.state]}</Pill>}
        </div>
        {r.note && <p className="mt-space-1 whitespace-pre-wrap break-words text-fg">{r.note}</p>}
        <p className="mt-space-1 text-fg-muted">
          Asked {when(r.created_at)}{r.handled_at ? ` · ${LABEL[r.status].toLowerCase()} ${when(r.handled_at)}${r.handled_by ? ` by ${r.handled_by}` : ""}` : ""}
          {inv && inv.state === "pending" ? ` · link works until ${when(inv.expires_at)}` : ""}
        </p>
        {fresh}
      </div>
      {onApprove && r.status === "new" && (
        <div className="flex shrink-0 gap-space-2">
          <button type="button" className={`${BUTTON} border-brand text-brand`} disabled={busy} onClick={onApprove} data-approve>Approve</button>
          <button type="button" className={BUTTON} disabled={busy} onClick={onDeny} data-deny>Deny</button>
        </div>
      )}
      {onApprove && inv && (inv.state === "pending" || inv.state === "expired") && (
        <div className="flex shrink-0 gap-space-2">
          <button type="button" className={BUTTON} disabled={busy} onClick={onResend} data-resend>New link</button>
          {inv.state === "pending" && <button type="button" className={BUTTON} disabled={busy} onClick={onRevoke} data-revoke>Revoke</button>}
        </div>
      )}
      {!onApprove && r.status === "new" && (
        <div className="flex shrink-0 gap-space-2">
          <button type="button" className={BUTTON} disabled={busy} onClick={() => onMark("invited")}>Mark invited</button>
          <button type="button" className={BUTTON} disabled={busy} onClick={() => onMark("dismissed")}>Dismiss</button>
        </div>
      )}
    </li>
  );
}

export default function InviteRequestsPanel() {
  const [filter, setFilter] = useState<Filter>("new");
  const [data, setData] = useState<InviteRequestList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<number | null>(null);
  const [fresh, setFresh] = useState<Record<number, { link: string; mailed: boolean }>>({});
  const [mailReady, setMailReady] = useState<boolean | null>(null);
  useEffect(() => { inviteRequestsApi.access().then((v) => setMailReady(v.mail_ready), () => setMailReady(null)); }, []);

  const load = useCallback(() => {
    setError(null);
    inviteRequestsApi.list(filter).then(setData, (e) => setError(friendlyError(e)));
  }, [filter]);
  useEffect(load, [load]);

  async function mark(id: number, status: "invited" | "dismissed") {
    setBusy(id);
    setError(null);
    try {
      await inviteRequestsApi.mark(id, status);
      load();
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setBusy(null);
    }
  }

  async function act(id: number, run: () => Promise<{ link: string | null; mailed: boolean } | null>) {
    setBusy(id);
    setError(null);
    try {
      const answer = await run();
      const link = answer?.link;
      if (answer && link) setFresh((f) => ({ ...f, [id]: { link, mailed: answer.mailed } }));
      load();
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Panel title="Invite requests" id="invite-requests"
      note="People who asked for access on the sign-in screen. Approve e-mails them a one-time invite link to create their own account; Deny sends nothing.">
      {mailReady === false && (
        <p role="status" data-mail-not-set-up className="mb-space-3 rounded-control border border-warn/40 bg-warn-tint px-space-3 py-space-2 text-t14 font-medium text-fg">
          Mail not set up - copy the link after Approve and send it yourself.
        </p>
      )}
      <div className="mb-space-3 flex flex-wrap gap-space-2" role="group" aria-label="Show requests">
        {FILTERS.map((f) => (
          <button key={f.id} type="button" aria-pressed={filter === f.id} onClick={() => setFilter(f.id)}
            className={`${BUTTON} ${filter === f.id ? "border-brand text-brand" : ""}`}>
            {f.label}{data && f.id !== "all" ? ` (${data.counts[f.id] ?? 0})` : ""}
          </button>
        ))}
      </div>
      {error && <p role="alert" className="mb-space-2 text-t12 text-down">{error}</p>}
      {!data ? (!error && <SkeletonRows rows={2} label="Loading" />) : data.requests.length === 0 ? (
        <p className="text-t12 text-fg-muted">No requests here.</p>
      ) : (
        <ul className="divide-y divide-subtle text-t12" data-invite-requests>
          {data.requests.map((r) => (
            <InviteRequestRow key={r.id} r={r} busy={busy === r.id} onMark={(status) => mark(r.id, status)}
              onApprove={() => { void act(r.id, async () => inviteRequestsApi.approve(r.id)); }}
              onDeny={() => { void act(r.id, async () => { await inviteRequestsApi.deny(r.id); return null; }); }}
              onResend={() => { const inv = r.invitation; if (inv) void act(r.id, async () => inviteRequestsApi.resend(inv.id)); }}
              onRevoke={() => {
                const inv = r.invitation;
                if (inv) void act(r.id, async () => { await inviteRequestsApi.revoke(inv.id); return null; });
              }}
              fresh={fresh[r.id] && r.invitation?.state === "pending" ? <FreshLink link={fresh[r.id].link} mailed={fresh[r.id].mailed} /> : undefined} />
          ))}
        </ul>
      )}
    </Panel>
  );
}

const MODE_CHOICES: { id: SignUpMode; label: string; hint: string }[] = [
  { id: "closed", label: "Closed", hint: "Request access - you approve each person" },
  { id: "code", label: "Code", hint: "A beta invite code is needed" },
  { id: "open", label: "Open", hint: "Anyone can create an account" },
];

/** Sign-up access order item 1: "Who can create an account" (stored in the self_signup / beta_cohort_gate switches). */
export function SignupAccessPanel() {
  const [view, setView] = useState<SignupAccessView | null>(null);
  const [mode, setMode] = useState<SignUpMode>("open");
  const [days, setDays] = useState(7);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    inviteRequestsApi.access().then((v) => { setView(v); setMode(v.mode); setDays(v.invite_days); }, (e) => setError(friendlyError(e)));
  }, []);

  async function save() {
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      const v = await inviteRequestsApi.setAccess(mode, days);
      setView(v);
      setSaved(true);
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel title="Who can create an account" id="signup-access"
      note="Closed: visitors request access and you approve each one. Code: a beta invite code is needed. Open: anyone can sign up. Approved invite links and valid codes always work.">
      {!view ? (!error && <SkeletonRows rows={2} label="Loading" />) : (
        <div className="space-y-space-3 text-t14" data-signup-access={view.mode}>
          <div role="radiogroup" aria-label="Who can create an account" className="grid grid-cols-1 gap-space-2 sm:grid-cols-3">
            {MODE_CHOICES.map((c) => (
              <button key={c.id} type="button" role="radio" aria-checked={mode === c.id} onClick={() => setMode(c.id)}
                data-mode-choice={c.id}
                className={`rounded-control border px-space-3 py-space-2 text-left ${mode === c.id ? "border-brand bg-surface-2" : "border-border bg-surface-1 hover:bg-surface-2"}`}>
                <span className="block font-semibold text-fg">{c.label}</span>
                <span className="block text-t12 text-fg-muted">{c.hint}</span>
              </button>
            ))}
          </div>
          <label className="flex flex-wrap items-center gap-space-2 text-fg">
            Invite link works for
            <input type="number" min={1} max={30} value={days} onChange={(e) => setDays(Math.max(1, Math.min(30, Number(e.target.value) || 1)))}
              className="h-11 w-20 rounded-control border border-border bg-surface-2 px-space-2 text-t14 text-fg md:h-9" />
            days
          </label>
          <div className="flex flex-wrap gap-space-2">
            <Pill tone={view.mail_ready ? "ok" : "warn"}>{view.mail_ready ? "Mail set up" : "Mail not set up - copy the link"}</Pill>
            <Pill tone={view.captcha_ready ? "ok" : "off"}>{view.captcha_ready ? "CAPTCHA on" : "CAPTCHA not set up"}</Pill>
          </div>
          <div className="flex items-center gap-space-3">
            <button type="button" className={`${BUTTON} border-brand text-brand`} disabled={busy || (mode === view.mode && days === view.invite_days)} onClick={save}>
              {busy ? "Saving…" : "Save"}
            </button>
            {saved && <span role="status" className="text-up">Saved</span>}
          </div>
        </div>
      )}
      {error && <p role="alert" className="mt-space-2 text-t12 text-down">{error}</p>}
    </Panel>
  );
}
