import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import clientSource from "../api/client.ts?raw";
import settingsSource from "../settings/SettingsSectionV2.tsx?raw";
import { TelegramMessagesBodyV2 } from "./TelegramMessagesV2";
import { HOURS_HELP, HOURS_LABEL, choiceBody, setHoursOnly, toggleCategory, type TelegramChoice } from "./telegramMessages";

/** TG-CAT: the Telegram messages card - one tick per kind, the market-hours switch, hidden until connected. */

const CHOICE: TelegramChoice = {
  connected: true, trading_hours_only: false,
  categories: [
    { key: "signals", label: "New signals", on: true, trading: true },
    { key: "briefs", label: "Daily briefs", on: false, trading: false },
    { key: "orders", label: "Entries and exits", on: true, trading: true },
  ],
};
const noop = () => undefined;
const render = (c: TelegramChoice | null) => renderToStaticMarkup(<TelegramMessagesBodyV2 choice={c} busy={false} note={null} onToggle={noop} onHours={noop} />);

describe("TG-CAT card", () => {
  it("one row per category with the server's label; Trading chip only on trading rows", () => {
    const html = render(CHOICE);
    for (const c of CHOICE.categories) expect(html).toContain(c.label);
    expect(html.match(/Trading</g)?.length).toBe(2);
    expect(html).toContain(HOURS_LABEL);
    expect(html).toContain(HOURS_HELP.replace("'", "&#x27;"));
    expect(html).toContain("data-details=\"telegram.messages.hours\"");
  });

  it("hidden when Telegram is not connected or not loaded", () => {
    expect(render({ ...CHOICE, connected: false })).toBe("");
    expect(render(null)).toBe("");
  });

  it("ticking a category sends the ticked keys; the switch sends trading_hours_only", () => {
    expect(choiceBody(CHOICE)).toEqual({ categories: ["signals", "orders"], trading_hours_only: false });
    expect(toggleCategory(CHOICE, "briefs")).toEqual({ categories: ["signals", "briefs", "orders"], trading_hours_only: false });
    expect(toggleCategory(CHOICE, "signals")).toEqual({ categories: ["orders"], trading_hours_only: false });
    expect(setHoursOnly(CHOICE, true)).toEqual({ categories: ["signals", "orders"], trading_hours_only: true });
  });

  it("is wired: PUT on the choice route, mounted in Settings", () => {
    expect(clientSource).toMatch(/\/alerts\/telegram\/choice", \{ method: "PUT", body: JSON\.stringify\(body\)/);
    expect(settingsSource).toContain("<TelegramMessagesV2 key={telegramChanged} />");
  });
});
