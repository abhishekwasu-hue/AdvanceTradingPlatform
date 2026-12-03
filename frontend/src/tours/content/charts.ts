import type { PageTour } from "../types";

/** MO2 part C: the Charts page tips. */
export const CHARTS_TOUR: PageTour = {
  id: "charts",
  steps: [
    { id: "symbol", target: "charts-toolbar", title: "Pick a symbol",
      body: "Search a symbol to open its chart." },
    { id: "timeframe", target: "charts-timeframes", title: "Choose a timeframe",
      body: "How long one candle lasts." },
    { id: "chart", target: "charts-chart", title: "Read the chart",
      body: "Drag left for older history." },
    { id: "indicators", target: "charts-indicators", title: "Add indicators",
      body: "Volume, RSI or a moving average." },
  ],
};
