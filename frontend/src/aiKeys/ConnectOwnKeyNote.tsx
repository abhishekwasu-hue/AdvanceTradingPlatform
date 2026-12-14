import { KeyRound } from "lucide-react";
import { InPlaceLink } from "../inplace/InPlaceLink";
import { SETTINGS_PATH } from "../settings/paths";

/** Owner decision AI-KEY: every user uses their own AI key - the one plain line an AI button shows without one. */
export const CONNECT_OWN_KEY = "Connect your own AI key";
export const CONNECT_OWN_KEY_LINK = "Settings › AI";
/** The server's "no key" codes: `ai_not_connected` (the one refusal) and the chart reader's own `not_connected`. */
export const NO_KEY_CODES: readonly string[] = ["ai_not_connected", "not_connected"];

export function isNoKeyCode(code: string | null | undefined): boolean {
  return !!code && NO_KEY_CODES.includes(code);
}

/** "Connect your own AI key" with the link to Settings › AI, one tap away. */
export default function ConnectOwnKeyNote({ className = "", text = CONNECT_OWN_KEY }: { className?: string; text?: string }) {
  return (
    <p role="alert" data-testid="connect-own-key" className={`flex flex-wrap items-center gap-space-2 rounded-control bg-warn-tint p-space-3 text-t14 text-fg ${className}`}>
      <KeyRound size={16} aria-hidden className="shrink-0" />
      <span className="font-semibold">{text}</span>
      <InPlaceLink to={SETTINGS_PATH.ai} data-testid="connect-own-key-link"
        className="inline-flex min-h-11 items-center font-semibold text-brand hover:underline md:min-h-0">{CONNECT_OWN_KEY_LINK}</InPlaceLink>
    </p>
  );
}
