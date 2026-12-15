import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import type { HubStatus } from "../live/liveTicks";
import { notificationEventWords } from "../ui/notificationWords";
import { FEED_TEXT, FeedDotView, feedState, feedTitle, showsWordOnPhone, type FeedState } from "./FeedDot";

/** STREAM-ALERT (owner 14 Dec): the top bar names the live price state - Live / Reconnecting / Delayed / Log in again. */

const hub = (state: HubStatus["state"], extra: Partial<HubStatus> = {}): HubStatus => ({
  state, broker: "upstox", broker_name: "Upstox", account_label: "primary", message: "", since: "", retry_seconds: null, ...extra,
});

const html = (state: FeedState, message?: string) =>
  renderToStaticMarkup(<MemoryRouter><FeedDotView state={state} message={message} /></MemoryRouter>);

describe("STREAM-ALERT: the stream state in the top bar", () => {
  const now = 100_000;

  it("names the four states the owner asked for", () => {
    expect(FEED_TEXT[feedState(hub("live"), null, true, now)!].label).toBe("Live");
    expect(FEED_TEXT[feedState(hub("reconnecting"), null, true, now)!].label).toBe("Reconnecting");
    expect(FEED_TEXT[feedState(hub("polling"), null, true, now)!].label).toBe("Delayed");
    expect(FEED_TEXT[feedState(hub("renew_needed"), null, true, now)!].label).toBe("Log in again");
  });

  it("a stream that is open but has no prices reads Delayed; a reconnect or a refused login wins over it", () => {
    expect(feedState(hub("live", { reason: "stalled" }), null, true, now)).toBe("delayed");
    expect(feedState(hub("reconnecting", { reason: "stalled" }), null, true, now)).toBe("reconnecting");
    expect(feedState(hub("renew_needed", { reason: "stalled" }), null, true, now)).toBe("renew");
    expect(feedState(hub("live", { reason: "stalled" }), null, false, now)).toBe("closed");     // market closed: no alarm
    expect(feedState(hub("live", { reason: null }), null, true, now)).toBe("live");
  });

  it("the tooltip is the server's own plain sentence for a problem, else the state's words", () => {
    expect(feedTitle("delayed", "No live prices from Upstox for a while.")).toBe("No live prices from Upstox for a while.");
    expect(feedTitle("delayed", "")).toBe(FEED_TEXT.delayed.title);
    expect(feedTitle("live", "Live prices from Upstox.")).toBe(FEED_TEXT.live.title);
  });

  it("every problem state shows its word on a phone too; Log in again opens the Broker page", () => {
    expect(showsWordOnPhone("live")).toBe(false);
    expect(showsWordOnPhone("closed")).toBe(false);
    for (const s of ["polling", "delayed", "reconnecting", "renew"] as FeedState[]) expect(showsWordOnPhone(s)).toBe(true);
    const renew = html("renew", "Your Upstox login has ended. Log in again to resume live prices.");
    expect(renew).toContain('href="/broker"');
    expect(renew).toContain("Log in again");
    expect(renew).toContain('title="Your Upstox login has ended. Log in again to resume live prices."');
    const delayed = html("delayed");
    expect(delayed).toContain('aria-label="Prices: Delayed"');
    expect(delayed).not.toContain("hidden lg:inline");
    expect(html("live")).toContain("hidden lg:inline");
  });

  it("uses design tokens only and no internal words", () => {
    for (const t of Object.values(FEED_TEXT)) {
      expect(t.dot).toMatch(/^bg-(up|warn|down|fg-muted)$/);
      expect(`${t.label} ${t.title}`).not.toMatch(/stalled|renew_needed|namespace|tick|websocket/i);
    }
    for (const s of Object.keys(FEED_TEXT) as FeedState[]) expect(html(s)).not.toMatch(/#[0-9a-f]{3,6}|rgb\(|\bpx-\d+px/i);
  });

  it("the alert's kind reads in plain words in the notifications list", () => {
    expect(notificationEventWords("LIVE_STREAM")).toBe("Live prices");
  });
});
