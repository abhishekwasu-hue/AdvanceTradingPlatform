/**
 * CH-EW (owner 8 Dec, "a way to take a screenshot of the chart"): the chart image with a one-line header - symbol,
 * timeframe and the time it was taken (IST) - and the three ways out: download a PNG, copy it, share it (phone).
 * Without React; the dialog is ScreenshotDialog.tsx. Nothing here touches an order or leaves the device by itself.
 */

/** The header strip's height and font (CSS pixels; the image keeps the chart canvas's device pixel ratio). */
export const HEADER_PX = 28;
export const HEADER_FONT_PX = 13;

export interface ShotHeader { symbol: string; timeframe: string; at: Date }

/** "08 Dec 2026, 14:35 IST": the moment the picture was taken, in Indian time. */
export function istStamp(at: Date): string {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: false,
  }).formatToParts(at);
  const get = (t: string) => parts.find((p) => p.type === t)?.value ?? "";
  return `${get("day")} ${get("month")} ${get("year")}, ${get("hour")}:${get("minute")} IST`;
}

/** The header's words: "NIFTY 50 · 15m · 08 Dec 2026, 14:35 IST". */
export const headerText = (h: ShotHeader) => [h.symbol, h.timeframe, istStamp(h.at)].filter(Boolean).join(" · ");

/** A file name with no spaces or odd characters: "NIFTY-50_15m_2026-12-08_1435.png" (IST). */
export function shotFileName(h: ShotHeader): string {
  const ist = new Date(h.at.getTime() + 5.5 * 3600 * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  const stamp = `${ist.getUTCFullYear()}-${pad(ist.getUTCMonth() + 1)}-${pad(ist.getUTCDate())}_${pad(ist.getUTCHours())}${pad(ist.getUTCMinutes())}`;
  const clean = (s: string) => s.trim().replace(/[^A-Za-z0-9.&-]+/g, "-").replace(/^-+|-+$/g, "");
  return `${[clean(h.symbol) || "chart", clean(h.timeframe)].filter(Boolean).join("_")}_${stamp}.png`;
}

/** The chart canvas under a header strip in the chart's own background and text colours. The header is drawn at the
 * canvas's scale (its width / the chart's CSS width), so the words stay sharp on a phone. */
export function composeShot(chart: HTMLCanvasElement, header: ShotHeader, colours: { bg: string; text: string }, cssWidth: number,
                            doc: Pick<Document, "createElement"> = document): HTMLCanvasElement {
  const scale = cssWidth > 0 ? chart.width / cssWidth : 1;
  const head = Math.round(HEADER_PX * scale);
  const out = doc.createElement("canvas");
  out.width = chart.width;
  out.height = chart.height + head;
  const ctx = out.getContext("2d");
  if (!ctx) return chart;
  ctx.fillStyle = colours.bg;
  ctx.fillRect(0, 0, out.width, out.height);
  ctx.fillStyle = colours.text;
  ctx.font = `600 ${Math.round(HEADER_FONT_PX * scale)}px sans-serif`;
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  ctx.fillText(headerText(header), Math.round(8 * scale), head / 2);
  ctx.drawImage(chart, 0, head);
  return out;
}

/** The canvas as a PNG blob (null when the browser cannot make one). */
export function toPng(canvas: HTMLCanvasElement): Promise<Blob | null> {
  return new Promise((resolve) => {
    try { canvas.toBlob((b) => resolve(b), "image/png"); } catch { resolve(null); }
  });
}

/** What this browser can do with the picture: copy needs the async clipboard with images, share the Web Share API with
 * files (phones). Download always works in a browser. */
export function shotAbilities(nav: Partial<Navigator> = typeof navigator === "undefined" ? {} : navigator,
                              win: { ClipboardItem?: unknown } = typeof window === "undefined" ? {} : (window as unknown as { ClipboardItem?: unknown })) {
  const copy = !!nav.clipboard && typeof nav.clipboard.write === "function" && typeof win.ClipboardItem === "function";
  const share = typeof nav.share === "function" && typeof nav.canShare === "function";
  return { copy, share };
}

export function downloadPng(blob: Blob, name: string, doc: Document = document) {
  const url = URL.createObjectURL(blob);
  const a = doc.createElement("a");
  a.href = url;
  a.download = name;
  doc.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export async function copyPng(blob: Blob): Promise<void> {
  const Item = (window as unknown as { ClipboardItem: new (items: Record<string, Blob>) => ClipboardItem }).ClipboardItem;
  await navigator.clipboard.write([new Item({ "image/png": blob })]);
}

/** Shares the picture as a file; false when this browser cannot share files (the caller says so). */
export async function sharePng(blob: Blob, name: string, title: string): Promise<boolean> {
  const file = new File([blob], name, { type: "image/png" });
  if (!navigator.canShare?.({ files: [file] })) return false;
  await navigator.share({ files: [file], title });
  return true;
}
