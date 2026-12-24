import { HOME } from "./deepLinks";

/**
 * Mobile B1 (MOBILE_APP_PLAN.md §3.2, owner order MOB 24 Dec): what the Android back button does. An open dialog or
 * sheet closes first (never a silent exit with a dialog open); inside the app it goes back one screen; at Home it asks
 * "Leave AiAlgoDesk?" before the app closes. Pure, so it is tested without a phone.
 */
export type BackAction = "close-dialog" | "back" | "ask-leave";

export function backAction(state: { dialogOpen: boolean; path: string; canGoBack: boolean }): BackAction {
  if (state.dialogOpen) return "close-dialog";
  if (state.path !== HOME) return "back";              // with no history (a screen a link opened): to Home, not out
  return "ask-leave";
}

export const LEAVE_TITLE = "Leave AiAlgoDesk?";
export const LEAVE_TEXT = "The app closes. Your plans, triggers and exits keep running on the server.";

/** An open Radix dialog or sheet on the page (they carry role="dialog" or "alertdialog" and data-state="open"). */
export const OPEN_DIALOG = '[role="dialog"][data-state="open"], [role="alertdialog"][data-state="open"]';

export function dialogIsOpen(doc: Pick<Document, "querySelector"> = document): boolean {
  return doc.querySelector(OPEN_DIALOG) !== null;
}

/**
 * Starts the listener (the app only; NativeFrame calls it). `askLeave` shows the in-app confirm and resolves true on
 * Leave. Returns the stop function.
 */
export async function startBackButton(askLeave: () => Promise<boolean>): Promise<() => void> {
  const { App } = await import("@capacitor/app");
  const handle = await App.addListener("backButton", ({ canGoBack }) => {
    const action = backAction({ dialogOpen: dialogIsOpen(), path: window.location.pathname, canGoBack });
    if (action === "close-dialog") {
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    } else if (action === "back") {
      if (canGoBack) window.history.back();
      else { window.history.replaceState(null, "", HOME); window.dispatchEvent(new PopStateEvent("popstate")); }
    } else {
      void askLeave().then((leave) => { if (leave) void App.exitApp(); });
    }
  });
  return () => { void handle.remove(); };
}
