import type { PageTour } from "../types";

/** MO2 part C: the Settings page tips. Settings redesign B: each step points at its row on the Settings index. */
export const SETTINGS_TOUR: PageTour = {
  id: "settings",
  steps: [
    { id: "appearance", target: "settings-appearance", title: "Make it comfortable",
      body: "Light or dark, and text size." },
    { id: "alerts", target: "settings-alerts", title: "Alerts on your phone",
      body: "Telegram or app notifications." },
    { id: "ai", target: "settings-ai", title: "Your own AI key",
      body: "Add your own AI key." },
    { id: "help", target: "settings-help", title: "Tips and help",
      body: "Show all tips again, or turn them off." },
  ],
};
