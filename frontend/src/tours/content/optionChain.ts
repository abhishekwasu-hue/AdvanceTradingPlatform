import type { PageTour } from "../types";

/** MO2 part C: the Option chain page tips. */
export const OPTION_CHAIN_TOUR: PageTour = {
  id: "option-chain",
  steps: [
    { id: "pick", target: "oc-pickers", title: "Pick a symbol and expiry",
      body: "Symbol and expiry." },
    { id: "summary", target: "oc-summary", title: "The key figures",
      body: "PCR, max pain and days to expiry." },
    { id: "chain", target: "oc-chain", title: "Read the chain",
      body: "Calls left, puts right; tap a row for its figures." },
  ],
};
