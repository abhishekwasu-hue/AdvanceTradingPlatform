import { useEffect, useMemo } from "react";
import type { LayerData } from "../charting/engine";
import type { Converters, Shape } from "../charting/geometry";
import { PA_COLORS } from "../charting/priceAction";
import { STUDY_COLORS } from "../charting/studies";
import { withAlpha } from "./chartTheme";
import type { ChartBar } from "./timeframes";

/**
 * VP-OI (owner 13 Dec, ported from the Trade chart): the volume profile and the open interest (OI) profile - horizontal
 * bars by PRICE over the loaded candles, not by time. Candles carry no ticks, so each candle's value is spread evenly over
 * the price bins its high-low range touches (the Trade chart's approximation). The bin with the most is drawn in a
 * stronger colour. Volume bars grow from the left edge, OI bars from the right, so both can be on together.
 * A description of past bars: it places, proposes and changes nothing.
 */
export const VOLUME_PROFILE_LAYER_ID = "volume_profile";
export const OI_PROFILE_LAYER_ID = "oi_profile";
/** How many price bins the loaded range is cut into (the Trade chart's 24). Display only. */
export const PROFILE_BINS = 24;
/** The longest bar, as a share of the price pane's width (the Trade chart's 25 %). */
export const PROFILE_MAX_WIDTH = 0.25;

export interface ProfileBin { low: number; high: number; value: number; top: boolean }

export const PROFILE_COLORS = {
  volume: { bar: withAlpha(PA_COLORS.trendline, 0.28), top: withAlpha(PA_COLORS.high, 0.6) },
  oi: { bar: withAlpha(PA_COLORS.structure, 0.28), top: withAlpha(STUDY_COLORS[4], 0.6) },
} as const;

type Field = "volume" | "oi";

const num = (v: unknown): number => (typeof v === "number" && Number.isFinite(v) ? v : 0);

/** The price-binned profile of `field` over `candles`: only bins holding something, lowest price first. */
export function priceBinnedProfile(candles: readonly ChartBar[], field: Field, bins = PROFILE_BINS): ProfileBin[] {
  if (!candles.length || bins <= 0) return [];
  let min = Infinity;
  let max = -Infinity;
  for (const c of candles) {
    if (Number.isFinite(c.low)) min = Math.min(min, c.low);
    if (Number.isFinite(c.high)) max = Math.max(max, c.high);
  }
  if (!(max > min)) return [];
  const size = (max - min) / bins;
  const sums = new Array<number>(bins).fill(0);
  const at = (p: number) => Math.max(0, Math.min(Math.floor((p - min) / size), bins - 1));
  for (const c of candles) {
    const v = num(field === "oi" ? c.oi : c.volume);
    if (v <= 0 || !Number.isFinite(c.low) || !Number.isFinite(c.high)) continue;
    const lo = at(c.low);
    const hi = at(c.high);
    const share = v / (hi - lo + 1);
    for (let i = lo; i <= hi; i += 1) sums[i] += share;
  }
  const most = Math.max(...sums);
  if (!(most > 0)) return [];
  return sums.flatMap((v, i) => (v > 0 ? [{ low: min + i * size, high: min + (i + 1) * size, value: v, top: v === most }] : []));
}

/** The bars in pane pixels: from the left edge (volume) or the right edge (OI). */
export function profileShapes(profile: readonly ProfileBin[], side: "left" | "right", colors: { bar: string; top: string }, c: Converters): Shape[] {
  const most = Math.max(0, ...profile.map((b) => b.value));
  if (!most || !c.width) return [];
  const longest = c.width * PROFILE_MAX_WIDTH;
  const out: Shape[] = [];
  for (const b of profile) {
    const yTop = c.y(b.high);
    const yBottom = c.y(b.low);
    if (yTop == null || yBottom == null) continue;
    const w = (b.value / most) * longest;
    const h = Math.max(1, yBottom - yTop - 1);
    out.push({ type: "rect", x: side === "left" ? 0 : c.width - w, y: yTop, w, h, fill: b.top ? colors.top : colors.bar });
  }
  return out;
}

export function profileLayerData(profile: readonly ProfileBin[], side: "left" | "right", colors: { bar: string; top: string }): LayerData | null {
  return profile.length ? { paint: (c) => profileShapes(profile, side, colors, c) } : null;
}

/** The plain line under the chart when a profile is on but has nothing to draw (null: it draws). */
export function profileNote(volumeOn: boolean, oiOn: boolean, volume: readonly ProfileBin[], oi: readonly ProfileBin[], loaded: boolean): string | null {
  if (!loaded) return null;
  const notes: string[] = [];
  if (volumeOn && !volume.length) notes.push("Volume profile: no volume on these bars.");
  if (oiOn && !oi.length) notes.push("OI profile: no open interest on these bars.");
  return notes.length ? notes.join(" ") : null;
}

interface LayerHost { setLayer(id: string, data: LayerData | null): void }

/** Draws the two profiles while each is on; returns the note to show when one has nothing to draw. */
export function useProfileLayers(engine: LayerHost | null, candles: readonly ChartBar[], volumeOn: boolean, oiOn: boolean): string | null {
  const volume = useMemo(() => (volumeOn ? priceBinnedProfile(candles, "volume") : []), [candles, volumeOn]);
  const oi = useMemo(() => (oiOn ? priceBinnedProfile(candles, "oi") : []), [candles, oiOn]);
  useEffect(() => {
    if (!engine) return undefined;
    engine.setLayer(VOLUME_PROFILE_LAYER_ID, profileLayerData(volume, "left", PROFILE_COLORS.volume));
    return () => engine.setLayer(VOLUME_PROFILE_LAYER_ID, null);
  }, [engine, volume]);
  useEffect(() => {
    if (!engine) return undefined;
    engine.setLayer(OI_PROFILE_LAYER_ID, profileLayerData(oi, "right", PROFILE_COLORS.oi));
    return () => engine.setLayer(OI_PROFILE_LAYER_ID, null);
  }, [engine, oi]);
  return profileNote(volumeOn, oiOn, volume, oi, candles.length > 0);
}
