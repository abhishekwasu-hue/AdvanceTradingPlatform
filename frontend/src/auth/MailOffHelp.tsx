import type { SupportHelp } from "../api/client";
import { formatDateIST, formatTimeIST } from "../ui/format";

/**
 * Live mail is not set up (GET /auth/sign-up-open `mail` false): the sign-in card never promises an e-mail that cannot
 * arrive. It says so and shows the support desk's own contact (the WhatsApp / e-mail the owner set, while the market is
 * open - app/support/desk.contact); outside the session, when it opens; with none set, a plain sentence.
 */
const linkClass = "font-medium text-brand hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand rounded-control";

export default function MailOffHelp({ what, help }: { what: string; help: SupportHelp | null | undefined }) {
  const reachable = !!help && !!(help.whatsapp_url || help.email);
  return (
    <div data-mail-off={reachable ? "contact" : help ? "closed-hours" : "none"} className="space-y-space-2 rounded-control border border-warn/40 bg-warn-tint px-space-3 py-space-3 text-t14 text-fg">
      <p className="font-medium">{what} by e-mail is not available yet.</p>
      {help && reachable ? (
        <p>
          Ask the support team to help you:{" "}
          {help.whatsapp_url && <a href={help.whatsapp_url} target="_blank" rel="noopener noreferrer" className={linkClass}>WhatsApp</a>}
          {help.whatsapp_url && help.email && " or "}
          {help.email && <a href={`mailto:${help.email}`} className={linkClass}>{help.email}</a>}
        </p>
      ) : help ? (
        <p>The support team answers while the market is open{help.next_open ? ` - next: ${formatDateIST(help.next_open)} ${formatTimeIST(help.next_open)}` : ""}.</p>
      ) : (
        <p>Ask the AiAlgoDesk team, or your organisation owner, to help you sign in.</p>
      )}
    </div>
  );
}
