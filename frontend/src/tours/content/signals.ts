import type { PageTour } from "../types";

/** MO2 part C: the Signals page tips. */
export const SIGNALS_TOUR: PageTour = {
  id: "signals",
  steps: [
    { id: "tabs", target: "signals-tabs", title: "Today, waiting and history",
      body: "Today, Waiting for you and History." },
    { id: "filters", target: "signals-filters", title: "Narrow the list",
      body: "Filter by source or symbol." },
    { id: "list", target: "signals-list", title: "What a signal means",
      body: "Nothing is placed until you approve." },
  ],
};
