import type { PageTour } from "../types";

/** MO2 part C: the Dashboard ("Today") tips. */
export const DASHBOARD_TOUR: PageTour = {
  id: "dashboard",
  steps: [
    { id: "strip", target: "dashboard-strip", title: "The market right now",
      body: "Indices, market status and today's P&L." },
    { id: "attention", target: "dashboard-attention", title: "Start here",
      body: "What is waiting for you." },
    { id: "positions", target: "dashboard-positions", title: "Your open positions",
      body: "Each position with its live P&L." },
    { id: "signals", target: "dashboard-signals", title: "New signals",
      body: "Today's signals." },
    { id: "nav-desktop", target: "nav-sidebar", only: "desktop", title: "Every page in one place",
      body: "Every page." },
    { id: "nav-phone", target: "nav-bottom", only: "phone", title: "Move between pages",
      body: "More holds every other page." },
  ],
};
