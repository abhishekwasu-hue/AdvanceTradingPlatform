import type { PageTour } from "../types";

/** P2-8 J6: the Journal page tips. The page opens on Today; the other tabs are named in the steps without a target (an
 * automatic tour plays only when every target is on the page). */
export const JOURNAL_TOUR: PageTour = {
  id: "journal",
  steps: [
    { id: "tabs", target: "journal-tabs", title: "Your journal, in tabs",
      body: "Today, trades, reviews, proof and plans." },
    { id: "today", target: "journal-today", title: "Before the open",
      body: "Your own plans and goals." },
    { id: "checkin", title: "The 20-second check-in",
      body: "How you felt and whether you followed your plan." },
    { id: "proof", title: "My proof",
      body: "Facts from your own trades." },
  ],
};
