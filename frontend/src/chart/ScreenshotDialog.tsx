import { Camera, Copy, Download, Share2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { LightweightEngine } from "../charting/lightweight";
import type { DrawingController } from "../charting/tools";
import { Button } from "../components/primitives/Button";
import { Dialog } from "../components/primitives/Dialog";
import type { ToolbarAction } from "./ChartToolbar";
import { composeShot, copyPng, downloadPng, sharePng, shotAbilities, shotFileName, toPng, type ShotHeader } from "./chartScreenshot";
import { readChartPalette } from "./chartTheme";

/**
 * CH-EW (owner 8 Dec): the chart's camera button and its dialog. The button clears the drawing selection (no handles in
 * the picture), takes the chart as it is shown (candles, layers, drawings) under a symbol / timeframe / time header, and
 * shows it with Download, Copy and Share (each only where the browser can). Nothing is sent anywhere by itself.
 */
export interface ScreenshotSource {
  engine: LightweightEngine | null;
  /** The chart element or one holding it (its `data-chart-theme` gives the colours). */
  root: Element | null;
  symbol: string;
  timeframe: string;
  /** The drawing tools, so the selection is cleared before the picture. */
  controller?: DrawingController | null;
}

const nextFrame = () => new Promise<void>((r) => (typeof requestAnimationFrame === "function" ? requestAnimationFrame(() => r()) : setTimeout(r, 16)));

export function useChartScreenshot(src: ScreenshotSource): { action: ToolbarAction; dialog: JSX.Element | null } {
  const [shot, setShot] = useState<{ blob: Blob; url: string; header: ShotHeader } | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const srcRef = useRef(src);
  srcRef.current = src;
  useEffect(() => () => { if (shot) URL.revokeObjectURL(shot.url); }, [shot]);

  const take = async () => {
    const s = srcRef.current;
    if (!s.engine || busy) return;
    setBusy(true);
    setNote(null);
    try {
      s.controller?.select(null);
      await nextFrame();
      await nextFrame();
      const canvas = s.engine.screenshot();
      if (!canvas) { setNote("The chart could not be captured. Try again once it has loaded."); return; }
      const palette = readChartPalette(s.root?.closest("[data-chart-theme]") ?? s.root?.querySelector("[data-chart-theme]") ?? s.root);
      const header: ShotHeader = { symbol: s.symbol, timeframe: s.timeframe, at: new Date() };
      const width = canvas.width / (window.devicePixelRatio || 1);       // the canvas is at device pixels
      const blob = await toPng(composeShot(canvas, header, { bg: palette.bg, text: palette.text }, width));
      if (!blob) { setNote("This browser could not make the picture."); return; }
      setShot({ blob, url: URL.createObjectURL(blob), header });
    } finally {
      setBusy(false);
    }
  };

  const action: ToolbarAction = {
    id: "screenshot", label: "Screenshot", title: "Take a screenshot of the chart", icon: <Camera size={16} aria-hidden />,
    disabled: !src.engine || busy, onClick: () => void take(), haspopup: "dialog", moreLabel: "Screenshot of the chart",
  };

  const close = () => { setShot(null); setNote(null); };
  const can = shotAbilities();
  const name = shot ? shotFileName(shot.header) : "";
  const run = async (fn: () => Promise<string | null>) => {
    try { setNote(await fn()); } catch (e) {
      if (e instanceof DOMException && e.name === "AbortError") return;      // he closed the share sheet
      setNote(e instanceof Error ? e.message : "That did not work.");
    }
  };
  const dialog = shot || note ? (
    <Dialog open onOpenChange={(o) => { if (!o) close(); }} title="Chart screenshot" wide bigClose
      footer={shot ? (
        <div className="flex flex-wrap items-center justify-end gap-space-2">
          {can.copy && <Button variant="outline" icon={<Copy size={16} aria-hidden />}
            onClick={() => void run(async () => { await copyPng(shot.blob); return "Copied. Paste it where you need it."; })}>Copy</Button>}
          {can.share && <Button variant="outline" icon={<Share2 size={16} aria-hidden />}
            onClick={() => void run(async () => ((await sharePng(shot.blob, name, `${shot.header.symbol} ${shot.header.timeframe}`)) ? null : "This device cannot share pictures; use Download."))}>Share</Button>}
          <Button variant="primary" icon={<Download size={16} aria-hidden />} onClick={() => { downloadPng(shot.blob, name); setNote(`Saved as ${name}.`); }}>Download</Button>
        </div>
      ) : undefined}>
      {shot && <img src={shot.url} alt={`Chart of ${shot.header.symbol}, ${shot.header.timeframe}`} className="max-h-[60vh] w-full rounded-control border border-subtle object-contain" />}
      {note && <p role="status" className="mt-space-2 text-t13 text-fg-muted">{note}</p>}
    </Dialog>
  ) : null;
  return { action, dialog };
}
