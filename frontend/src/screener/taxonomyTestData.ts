/**
 * Test data only (TPL-SCR-2): the server's default sample lists no library screen any more - the starters are builder
 * examples (`examples`), out of the gallery. The gallery and filter tests run on those real filed rows put back in the
 * screen list (as the server filed them before), with the matrix and the total recomputed.
 */
import type { Taxonomy } from "./taxonomy";

export function examplesAsScreens(t: Taxonomy): Taxonomy {
  const screens = [...(t.examples ?? []), ...t.screens];
  const matrix = Object.fromEntries(t.methods.map((m) => [m.id, Object.fromEntries(t.setups.map((s) => [s.id, 0]))]));
  for (const s of screens) matrix[s.method][s.setup] += 1;
  return { ...t, screens, matrix, total: screens.length, examples: [] };
}
