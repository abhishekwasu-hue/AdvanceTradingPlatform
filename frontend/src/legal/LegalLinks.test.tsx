import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import signInSource from "../auth/SignInScreen.tsx?raw";
import LegalLinks from "./LegalLinks";
import linksSource from "./LegalLinks.tsx?raw";

describe("owner 10 Dec: the home page links the legal pages (Google consent-screen check)", () => {
  it("shows nothing until the server lists the legal pages, and nothing while they are off", () => {
    expect(renderToStaticMarkup(<MemoryRouter><LegalLinks /></MemoryRouter>)).toBe("");
    expect(linksSource).toContain("api.legalDocuments()");
    expect(linksSource).toMatch(/\.catch\(\(\) => \{ if \(live\) setOn\(false\); \}\)/);
    expect(linksSource).toContain("legalPath(s)");
  });

  it("sits in the sign-in screen's footer with the copyright line under it", () => {
    expect(signInSource).toContain("<SiteLinks /><LegalLinks /><LookInsideLink /></footer>");
    expect(signInSource.indexOf("<LegalLinks />")).toBeLessThan(signInSource.indexOf("{COPYRIGHT_LINE}"));
  });
});
