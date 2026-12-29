import type { StrategyInfo } from "../types";

/** TPL-SCR-2 (owner order): the strategies a list or picker offers. The retired built-in strategies are left out; a bot
 * already running one keeps it (name lookups read the full list), and `keep` holds ids that must stay visible (a strategy
 * already shown on the chart, or the one already chosen). */
export function pickable<T extends Pick<StrategyInfo, "id" | "retired">>(list: T[], keep: Iterable<string> = []): T[] {
  const kept = new Set(keep);
  return list.filter((s) => !s.retired || kept.has(s.id));
}
