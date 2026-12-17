import { PositionsPanelV2 } from "./PanelsV2";
import { usePositionPrices } from "./positionPrices";
import type { PortfolioExposure, TradeRecord } from "../types";

/** OPT-LTP: the positions panel with each open position's live price (and so its P&L and the total) on top of the
 * 30 s positions read - every tick, else about once a second while the market is open (positionPrices.ts). Only this
 * panel re-renders on a price; the rows, the Exit buttons and every order path are the panel's own, unchanged. */
export function LivePositionsPanelV2({ hub, fast, exposure, ...props }: Parameters<typeof PositionsPanelV2>[0] & { hub: boolean; fast: boolean }) {
  const positions: readonly TradeRecord[] | null = props.read.status === "ok" ? props.read.value : null;
  const live: PortfolioExposure | null = usePositionPrices(positions, exposure ?? null, { hub, fast });
  return <PositionsPanelV2 {...props} exposure={live} />;
}
