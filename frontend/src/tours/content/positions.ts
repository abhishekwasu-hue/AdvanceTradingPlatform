import type { PageTour } from "../types";

/** MO2 part C: the My positions page tips. */
export const POSITIONS_TOUR: PageTour = {
  id: "positions",
  steps: [
    { id: "summary", target: "positions-summary", title: "Your positions in numbers",
      body: "Open positions, live P&L and booked today." },
    { id: "list", target: "positions-list", title: "Each position",
      body: "Every open position with its live price." },
    { id: "tools", target: "positions-tools", title: "Your paper account",
      body: "Pretend money for paper trades." },
  ],
};
