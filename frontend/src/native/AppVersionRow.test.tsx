import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import settingsSource from "../settings/SettingsSectionV2.tsx?raw";
import { AppVersionRow } from "./AppVersionRow";

describe("App version row (mobile B1 About)", () => {
  it("shows nothing on the web", () => {
    expect(renderToStaticMarkup(<AppVersionRow native={false} />)).toBe("");
  });
  it("shows the row inside the app", () => {
    const html = renderToStaticMarkup(<AppVersionRow native />);
    expect(html).toContain("data-app-version");
    expect(html).toContain("App version");
  });
  it("sits in Settings › Help", () => {
    expect(settingsSource).toContain("<AppVersionRow />");
  });
});
