import { describe, expect, it } from "vitest";
import { backAction, dialogIsOpen, LEAVE_TEXT, LEAVE_TITLE, OPEN_DIALOG } from "./backButton";

describe("Android back button (mobile B1)", () => {
  it("closes an open dialog first, wherever the user is", () => {
    expect(backAction({ dialogOpen: true, path: "/", canGoBack: false })).toBe("close-dialog");
    expect(backAction({ dialogOpen: true, path: "/positions", canGoBack: true })).toBe("close-dialog");
  });
  it("goes back one screen inside the app, and to Home from a screen a link opened", () => {
    expect(backAction({ dialogOpen: false, path: "/positions", canGoBack: true })).toBe("back");
    expect(backAction({ dialogOpen: false, path: "/positions", canGoBack: false })).toBe("back");
  });
  it("asks before leaving at Home - never a silent exit", () => {
    expect(backAction({ dialogOpen: false, path: "/", canGoBack: true })).toBe("ask-leave");
    expect(backAction({ dialogOpen: false, path: "/", canGoBack: false })).toBe("ask-leave");
    expect(LEAVE_TITLE).toBe("Leave AiAlgoDesk?");
    expect(LEAVE_TEXT).toContain("keep running on the server");
  });
  it("asks the page for an open dialog or sheet only (Radix marks them data-state=open)", () => {
    const asked: string[] = [];
    const page = (found: boolean) => ({ querySelector: (q: string) => { asked.push(q); return found ? ({} as Element) : null; } });
    expect(dialogIsOpen(page(false))).toBe(false);
    expect(dialogIsOpen(page(true))).toBe(true);
    expect(asked[0]).toBe(OPEN_DIALOG);
    expect(OPEN_DIALOG).toContain('[role="dialog"][data-state="open"]');
    expect(OPEN_DIALOG).toContain('[role="alertdialog"][data-state="open"]');
  });
});
