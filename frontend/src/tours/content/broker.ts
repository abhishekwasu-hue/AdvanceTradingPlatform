import type { PageTour } from "../types";

/** MO2 part C: the Broker page tips. */
export const BROKER_TOUR: PageTour = {
  id: "broker",
  steps: [
    { id: "what", target: "broker-connect", title: "Why connect a broker",
      body: "Live prices and charts come through your broker." },
    { id: "pick", target: "broker-tiles", title: "Pick your broker",
      body: "Tap your broker's logo." },
    { id: "result", target: "broker-advanced", title: "When it is connected",
      body: "A green dot shows it is connected." },
  ],
};
