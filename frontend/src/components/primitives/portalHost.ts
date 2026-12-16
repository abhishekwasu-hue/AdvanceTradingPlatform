/**
 * CHART-FS (owner 16 Dec): a panel opened while part of the page is in the browser's own full screen (the Charts page)
 * must open inside that part - the browser shows nothing outside the full-screen element. Read when the panel renders.
 */
export function portalHost(): HTMLElement | undefined {
  if (typeof document === "undefined" || typeof HTMLElement === "undefined") return undefined;
  const el = document.fullscreenElement;
  return el instanceof HTMLElement ? el : undefined;
}
