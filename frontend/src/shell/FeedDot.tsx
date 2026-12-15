import { useEffect, useState } from "react";
import { STREAM_DOWN_NOTICE_MS, liveTicks, type HubStatus } from "../live/liveTicks";
import type { SystemStatus } from "../types";
import { InPlaceLink } from "../inplace/InPlaceLink";

/**
 * UX-7 (owner order UX-2, 25 Oct): one small dot in the header that says how fresh the prices are - green "Live",
 * amber "Reconnecting" / "Prices every few seconds", red "Broker login needed", grey "Market closed". Words go with the
 * colour (the label on desktop, the screen-reader name and tooltip everywhere), never colour alone. Shown only when
 * live prices are on (flag `data_hub`) for a signed-in user; it reads the same connection state as the live-prices
 * notice (src/live/liveTicks.ts) and the NSE session from the shared status read.
 * STREAM-ALERT (owner 14 Dec): the four states he named - Live / Reconnecting / Delayed / Log in again. "Delayed" = no
 * live stream right now (prices every few seconds) or the stream is open but no price came for a while (the server's
 * `reason: "stalled"`). Every state but Live also shows its word on a phone; "Log in again" opens the Broker page. The
 * tooltip is the server's own plain sentence when it sent one.
 */
export type FeedState = "live" | "polling" | "delayed" | "reconnecting" | "renew" | "closed";

export const FEED_TEXT: Record<FeedState, { label: string; title: string; dot: string }> = {
  live: { label: "Live", title: "Live prices from your broker connection.", dot: "bg-up" },
  polling: { label: "Delayed", title: "Prices refresh every few seconds (no live stream right now).", dot: "bg-warn" },
  delayed: { label: "Delayed", title: "No live prices for a while. Reconnecting; prices refresh every few seconds until then.", dot: "bg-warn" },
  reconnecting: { label: "Reconnecting", title: "Live prices are reconnecting. Prices may be a few seconds old.", dot: "bg-warn" },
  renew: { label: "Log in again", title: "Your broker login has ended. Log in again on the Broker page to get live prices.", dot: "bg-down" },
  closed: { label: "Market closed", title: "The market is closed. Prices are from the last session close.", dot: "bg-fg-muted" },
};

/** The dot's state, or null (nothing known yet). The market being closed wins over a quiet stream. Pure. */
export function feedState(hub: HubStatus | null, streamDownSince: number | null, marketOpen: boolean | null, now: number): FeedState | null {
  if (hub?.state === "renew_needed") return "renew";
  if (marketOpen === false) return "closed";
  if (!hub) return null;
  if (hub.state === "reconnecting" || hub.state === "connecting") return "reconnecting";
  if (streamDownSince !== null && now - streamDownSince >= STREAM_DOWN_NOTICE_MS) return "reconnecting";
  if (hub.reason === "stalled") return "delayed";
  if (hub.state === "polling") return "polling";
  return "live";
}

/** Whether the NSE session is open, from the shared status read (null: not known). Pure. */
export function nseOpen(status: SystemStatus | null): boolean | null {
  const s = status?.sessions?.NSE;
  return s ? s.is_open : null;
}

function useFeedState(enabled: boolean, marketOpen: boolean | null): { state: FeedState; message: string } | null {
  const [, bump] = useState(0);
  useEffect(() => {
    if (!enabled) return undefined;
    const store = liveTicks();
    const off = store.onStatus(() => bump((n) => n + 1));
    const timer = setInterval(() => { if (store.streamDownSince !== null) bump((n) => n + 1); }, 1000);
    return () => { off(); clearInterval(timer); };
  }, [enabled]);
  if (!enabled) return null;
  const store = liveTicks();
  const state = feedState(store.status, store.streamDownSince, marketOpen, Date.now());
  return state ? { state, message: store.status?.message ?? "" } : null;
}

/** The tooltip: the server's plain sentence for a connection problem, else the state's own words. Pure. */
export function feedTitle(state: FeedState, message: string | null | undefined): string {
  const own = (message ?? "").trim();
  return own && state !== "live" && state !== "closed" ? own : FEED_TEXT[state].title;
}

/** Whether the word shows on a phone too (every state but Live and Market closed: those keep the dot only). Pure. */
export const showsWordOnPhone = (state: FeedState): boolean => state !== "live" && state !== "closed";

export function FeedDotView({ state, message }: { state: FeedState; message?: string | null }) {
  const t = FEED_TEXT[state];
  const title = feedTitle(state, message);
  const inner = (
    <>
      <span aria-hidden className={`inline-block h-2 w-2 shrink-0 rounded-pill ${t.dot}`} />
      <span className={`${showsWordOnPhone(state) ? "inline" : "hidden lg:inline"} whitespace-nowrap ${state === "renew" ? "text-down" : ""}`}>{t.label}</span>
    </>
  );
  const box = "inline-flex h-11 shrink-0 items-center gap-space-1 px-space-1 text-t12 font-medium text-fg-muted md:h-9";
  if (state === "renew") {
    return (
      <InPlaceLink to="/broker" role="status" aria-label={`Prices: ${t.label}`} title={title} data-feed={state}
        className={`${box} rounded-control focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand`}>
        {inner}
      </InPlaceLink>
    );
  }
  return (
    <span role="status" aria-label={`Prices: ${t.label}`} title={title} data-feed={state} className={box}>
      {inner}
    </span>
  );
}

export function FeedDot({ enabled, status }: { enabled: boolean; status: SystemStatus | null }) {
  const feed = useFeedState(enabled, nseOpen(status));
  return feed ? <FeedDotView state={feed.state} message={feed.message} /> : null;
}
