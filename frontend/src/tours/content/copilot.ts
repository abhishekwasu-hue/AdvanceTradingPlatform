import type { PageTour } from "../types";

/** MO2-2: the AI Copilot page tips (the chat-first page at /copilot; its older tool pages have no tips). */
export const COPILOT_TOUR: PageTour = {
  id: "copilot",
  steps: [
    { id: "ask", target: "copilot-ask", only: "desktop", title: "Ask in your own words",
      body: "Type a question and press Ask." },
    { id: "ask-phone", target: "copilot-ask", only: "phone", title: "Ask in your own words",
      body: "Type a question and tap the arrow." },
    { id: "market", target: "copilot-market", title: "Today's market in numbers",
      body: "Indices, volatility and FII net." },
    { id: "jobs", target: "copilot-jobs", title: "Quick questions",
      body: "One tap asks it." },
    { id: "more", target: "copilot-more", title: "More Copilot tools",
      body: "The Copilot never places, changes or cancels an order." },
  ],
};
