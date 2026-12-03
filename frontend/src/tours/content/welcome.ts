import type { WelcomeCard } from "../types";

/** MO2 part C: the welcome tour on the first sign-in - four cards, ending on "Connect your broker" (the Broker page). */
export const WELCOME: readonly WelcomeCard[] = [
  {
    id: "what",
    title: "Welcome to AiAlgoDesk",
    body: "Signals for the setups you choose, and paper trading.",
  },
  {
    id: "broker",
    title: "Connect your broker",
    body: "Live prices and charts come through your broker.",
  },
  {
    id: "paper",
    title: "Your trading bot",
    body: "Paper mode trades with pretend money.",
  },
  {
    id: "alerts",
    title: "Get alerts on your phone",
    body: "Telegram or app notifications, in Settings.",
  },
];

/** The last card's button: the Broker page. */
export const WELCOME_CTA = { label: "Connect your broker", to: "/broker" } as const;
