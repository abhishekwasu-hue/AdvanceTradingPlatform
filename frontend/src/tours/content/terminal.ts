import type { PageTour } from "../types";

/** Trading Terminal T1 (owner decision T-D1: a new user starts on the simple "Option seller" layout, with a page tour). */
export const TERMINAL_TOUR: PageTour = {
  id: "terminal",
  steps: [
    { id: "layouts", target: "terminal-layouts", only: "desktop", title: "Your layout",
      body: "Drag, resize and save your layout." },
    { id: "panels", target: "terminal-panels", title: "Chart, chain and order together",
      body: "Chart, chain and order panel." },
    { id: "status", target: "terminal-status", title: "The status bar",
      body: "Today's P&L, funds and margin." },
    { id: "practice", title: "Practice first",
      body: "Practice mode: no real order is sent." },
  ],
};
