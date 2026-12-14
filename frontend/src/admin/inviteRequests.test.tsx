import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const request = vi.fn();
vi.mock("../api/client", () => ({ request: (...args: unknown[]) => request(...args) }));

import { FreshLink, InviteRequestRow, inviteRequestsApi, type InviteRequestItem } from "./InviteRequestsPanel";
import consoleSource from "./AdminConsoleV2.tsx?raw";

/** M95 PR-3 (M95-Q3): Admin › Users & business › Invite requests. */

const base: InviteRequestItem = {
  id: 4, email: "friend@example.com", note: "A friend of the owner", status: "new", created_at: "2026-11-10T09:00:00Z",
  handled_by: null, handled_at: null,
};
const row = (r: InviteRequestItem) => renderToStaticMarkup(<ul><InviteRequestRow r={r} busy={false} onMark={() => {}} /></ul>);

describe("an invite request", () => {
  it("a new one: the address, the note, 'New' and the two marks", () => {
    const html = row(base);
    expect(html).toContain("friend@example.com");
    expect(html).toContain("A friend of the owner");
    expect(html).toContain(">New</span>");
    expect(html).toContain("Mark invited");
    expect(html).toContain("Dismiss");
  });

  it("a handled one: who and when, no marks", () => {
    const html = row({ ...base, status: "invited", handled_by: "admin@example.com", handled_at: "2026-11-10T10:00:00Z" });
    expect(html).toContain(">Invited</span>");
    expect(html).toContain("by admin@example.com");
    expect(html).not.toContain("Mark invited");
  });

  it("is shown in Users & business", () => {
    expect(consoleSource).toContain("<UsersPanel /><InviteRequestsPanel /><SignupAccessPanel />");
  });
});

describe("the admin calls", () => {
  beforeEach(() => request.mockReset());

  it("list by status and mark one", async () => {
    request.mockResolvedValue({});
    await inviteRequestsApi.list("new");
    expect(request).toHaveBeenCalledWith("/admin/invite-requests?status=new");
    await inviteRequestsApi.mark(4, "dismissed");
    expect(request).toHaveBeenLastCalledWith("/admin/invite-requests/4", { method: "PATCH", body: JSON.stringify({ status: "dismissed" }) });
  });
});

/** Sign-up access order: Approve / Deny, the invite link (Copy link; "mail not set up"), New link / Revoke. */
describe("approving a request", () => {
  const actions = { onApprove: () => {}, onDeny: () => {}, onResend: () => {}, onRevoke: () => {} };
  it("a new one: Approve and Deny instead of the old marks", () => {
    const html = renderToStaticMarkup(<ul><InviteRequestRow r={{ ...base, name: "Ravi" }} busy={false} onMark={() => {}} {...actions} /></ul>);
    expect(html).toContain(">Approve</button>");
    expect(html).toContain(">Deny</button>");
    expect(html).toContain("Ravi");
    expect(html).not.toContain("Mark invited");
  });

  it("an approved one with a pending link: New link and Revoke, until when the link works", () => {
    const r: InviteRequestItem = { ...base, status: "invited", handled_at: "2026-11-10T10:00:00Z",
      invitation: { id: 9, state: "pending", expires_at: "2026-11-17T10:00:00Z", mailed: false } };
    const html = renderToStaticMarkup(<ul><InviteRequestRow r={r} busy={false} onMark={() => {}} {...actions} /></ul>);
    expect(html).toContain(">New link</button>");
    expect(html).toContain(">Revoke</button>");
    expect(html).toContain("Link sent");
    expect(html).toContain("link works until");
    expect(html).not.toContain(">Approve</button>");
  });

  it("mail not set up: the line says so and Copy link is there", () => {
    const html = renderToStaticMarkup(<FreshLink link="https://x.example/?signup_invite=abc" mailed={false} />);
    expect(html).toContain("Mail not set up - copy the link");
    expect(html).toContain(">Copy link</button>");
    expect(html).toContain("signup_invite=abc");
    expect(renderToStaticMarkup(<FreshLink link="l" mailed />)).toContain("Invite link e-mailed");
  });

  it("the calls", async () => {
    request.mockReset();
    request.mockResolvedValue({});
    await inviteRequestsApi.approve(4);
    expect(request).toHaveBeenLastCalledWith("/admin/invite-requests/4/approve", { method: "POST" });
    await inviteRequestsApi.deny(4);
    expect(request).toHaveBeenLastCalledWith("/admin/invite-requests/4/deny", { method: "POST" });
    await inviteRequestsApi.resend(9);
    expect(request).toHaveBeenLastCalledWith("/admin/signup-access/invitations/9/resend", { method: "POST" });
    await inviteRequestsApi.revoke(9);
    expect(request).toHaveBeenLastCalledWith("/admin/signup-access/invitations/9/revoke", { method: "POST" });
    await inviteRequestsApi.setAccess("closed", 7);
    expect(request).toHaveBeenLastCalledWith("/admin/signup-access", { method: "PUT", body: JSON.stringify({ mode: "closed", invite_days: 7 }) });
  });
});
