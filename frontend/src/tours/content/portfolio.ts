import type { PageTour } from "../types";

/** MO2 part C: the My portfolio page tips. */
export const PORTFOLIO_TOUR: PageTour = {
  id: "portfolio",
  steps: [
    { id: "summary", target: "portfolio-summary", title: "Where your money is",
      body: "Open value, open P&L, booked and risk at stops." },
    { id: "allocation", target: "portfolio-allocation", title: "Symbol by symbol",
      body: "Each symbol's share of your capital." },
    { id: "booked", target: "portfolio-booked", title: "Booked over time",
      body: "Booked P&L after each closed trade." },
  ],
};
