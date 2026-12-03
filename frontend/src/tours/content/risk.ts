import type { PageTour } from "../types";

/** MO2 part C: the Risk page tips. M64: the limits are set on Settings › Risk limits; this page keeps today's numbers and
 * the market events, so the steps point at what is on it. */
export const RISK_TOUR: PageTour = {
  id: "risk",
  steps: [
    { id: "today", target: "risk-today", title: "Today's limits",
      body: "Your loss limits for today and per trade." },
    { id: "limits", target: "risk-limits-link", title: "Set your own limits",
      body: "Settings, Risk limits." },
    { id: "events", target: "risk-events", title: "Market event days",
      body: "Exits are never blocked." },
  ],
};
