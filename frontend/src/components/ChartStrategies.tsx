import { Rocket } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import type { ChartRunResponse, Deployment, OHLCVBar, StrategyInfo } from "../types";
import type { ChartMarker, PriceLineSpec } from "../charting/markers";
import { signClass } from "./ui";
import { errorSentence } from "../api/errors";
import { toast } from "./Toast";
import { formatNumber, formatSignedINR } from "../ui/format";
import { pickable } from "../ui/pickable";

/**
 * Phase AO: strategies on the chart. Each inbuilt strategy gets two switches:
 *
 * * **Chart** - the backend walks the strategy over the candles on screen (the backtest engine,
 *   POST /strategies/{id}/chart-run) and the chart draws every entry and exit, the last signal's
 *   entry / stop / targets, and the strategy's win rate and P&L on that data.
 * * **Deploy** - a PAPER deployment of the strategy on this symbol: on = create (or resume) it, off =
 *   pause it. The trading worker runs it from then on, browser open or not. LIVE stays on the
 *   Autopilot page behind the Go-Live checklist.
 */

const PALETTE = ["#38bdf8", "#f472b6", "#a3e635", "#fbbf24", "#c084fc", "#fb7185", "#34d399", "#60a5fa", "#f97316", "#e879f9", "#22d3ee", "#facc15"];

export function strategyLabel(name: string): string {
  const word = name.replace(/[^A-Za-z0-9 ]/g, " ").trim().split(/\s+/)[0] ?? name;
  return word.length > 8 ? word.slice(0, 8) : word;
}

function Switch({ on, onChange, disabled, title }: { on: boolean; onChange: (v: boolean) => void; disabled?: boolean; title?: string }) {
  return (
    <button type="button" role="switch" aria-checked={on} disabled={disabled} title={title} onClick={() => onChange(!on)}
            className={`relative h-4 w-7 shrink-0 rounded-full transition-colors disabled:opacity-40 ${on ? "bg-brand" : "bg-fg-muted/40"}`}>
      <span className={`absolute top-0.5 h-3 w-3 rounded-full bg-surface-1 shadow ring-1 ring-border transition-all ${on ? "left-3.5" : "left-0.5"}`} />
    </button>
  );
}

export interface ChartStrategiesState {
  open: boolean;
  setOpen: (v: boolean) => void;
  onCount: number;
  markers: ChartMarker[];
  priceLines: PriceLineSpec[];
  /** default_params of the strategies shown, so the chart turns their indicators on. */
  shownParams: Record<string, unknown>[];
  panel: JSX.Element | null;
}

export function useChartStrategies({ enabled, candles, symbol, timeframe, exchange = "NSE", deployable = false, onTimeframeChange }: {
  enabled: boolean; candles: OHLCVBar[]; symbol?: string; timeframe?: string; exchange?: string; deployable?: boolean;
  onTimeframeChange?: (tf: string) => void;
}): ChartStrategiesState {
  const { user } = useAuth();
  const [open, setOpen] = useState(false);
  const [strategies, setStrategies] = useState<StrategyInfo[]>([]);
  const [shown, setShown] = useState<Set<string>>(new Set());
  const [runs, setRuns] = useState<Record<string, ChartRunResponse | { error: string }>>({});
  const [busy, setBusy] = useState<Set<string>>(new Set());
  const [deployments, setDeployments] = useState<Deployment[]>([]);
  const [deployMsg, setDeployMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!enabled || !open || strategies.length) return;
    api.listStrategies().then(setStrategies).catch(() => setStrategies([]));
  }, [enabled, open, strategies.length]);

  const sym = (symbol ?? "").trim().toUpperCase();
  const canDeploy = deployable && !!user && !!sym;
  const refreshDeployments = () => { if (canDeploy) api.listDeployments().then(setDeployments).catch((e) => toast.error(errorSentence(e))); };
  useEffect(() => { if (open) refreshDeployments(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [open, canDeploy, sym]);

  // Re-run the shown strategies when a new candle arrives (not on every live tick) or the timeframe changes.
  const lastTs = candles.length ? candles[candles.length - 1].timestamp : "";
  const runKey = `${sym}|${timeframe}|${candles.length}|${lastTs}`;
  const candlesRef = useRef(candles); candlesRef.current = candles;
  useEffect(() => {
    if (!enabled || shown.size === 0 || !timeframe || candlesRef.current.length === 0) return;
    let cancelled = false;
    const t = window.setTimeout(() => {
      for (const id of shown) {
        setBusy((b) => new Set(b).add(id));
        api.strategyChartRun(id, sym || "CHART", timeframe, candlesRef.current)
          .then((r) => { if (!cancelled) setRuns((prev) => ({ ...prev, [id]: r })); })
          .catch((e) => { if (!cancelled) setRuns((prev) => ({ ...prev, [id]: { error: String(e).replace(/^Error:\s*/, "") } })); })
          .finally(() => setBusy((b) => { const n = new Set(b); n.delete(id); return n; }));
      }
    }, 350);
    return () => { cancelled = true; window.clearTimeout(t); };
  }, [enabled, shown, runKey, timeframe, sym]);

  const color = (id: string) => PALETTE[Math.max(0, strategies.findIndex((s) => s.id === id)) % PALETTE.length];

  const { markers, priceLines } = useMemo(() => {
    const m: ChartMarker[] = [];
    const lines: PriceLineSpec[] = [];
    for (const id of shown) {
      const r = runs[id];
      if (!r || "error" in r || !r.compatible) continue;
      const c = color(id);
      const tag = strategyLabel(r.strategy_name);
      for (const t of r.trades) {
        const long = t.direction === "LONG";
        m.push({ timestamp: t.entry_time, position: long ? "belowBar" : "aboveBar", color: c, shape: long ? "arrowUp" : "arrowDown", text: `${tag} ${long ? "L" : "S"}` });
        if (t.exit_time) {
          const won = (t.pnl ?? 0) >= 0;
          m.push({ timestamp: t.exit_time, position: long ? "aboveBar" : "belowBar", color: won ? "up" : "down", shape: "circle", text: `${won ? "+" : ""}${Math.round(t.pnl ?? 0)}` });
        }
      }
      const s = r.last_signal;
      if (s && s.direction !== "NO_TRADE" && s.entry != null) {
        lines.push({ price: s.entry, color: c, title: `${tag} entry` });
        if (s.stop_loss != null) lines.push({ price: s.stop_loss, color: "down", title: `${tag} SL` });
        if (s.target1 != null) lines.push({ price: s.target1, color: "up", title: `${tag} T1` });
      }
    }
    return { markers: m, priceLines: lines };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shown, runs, strategies]);

  const shownParams = useMemo(() => strategies.filter((s) => shown.has(s.id)).map((s) => ({ ...s.default_params, __id: s.id })), [strategies, shown]);

  const toggleShown = (id: string, on: boolean) => setShown((prev) => { const n = new Set(prev); if (on) n.add(id); else n.delete(id); return n; });

  const depFor = (id: string) => deployments.find((d) => d.strategy_id === id && d.symbol.toUpperCase() === sym && d.status !== "STOPPED");
  const toggleDeploy = async (s: StrategyInfo, on: boolean) => {
    setDeployMsg(null);
    try {
      const dep = depFor(s.id);
      if (on) {
        if (dep && dep.status === "PAUSED") await api.resumeDeployment(dep.id);
        else if (!dep) await api.createDeployment({ strategy_id: s.id, symbol: sym, exchange, mode: "PAPER", instrument_kind: "UNDERLYING" });   // M68 PR-8: base = the strategy's own candle
        setDeployMsg(`${s.name} is running on ${sym} (PAPER).`);
      } else if (dep) {
        await api.pauseDeployment(dep.id, "paused from the chart");
        setDeployMsg(`${s.name} on ${sym} paused.`);
      }
    } catch (e) { setDeployMsg(String(e).replace(/^Error:\s*/, "")); }
    refreshDeployments();
  };

  const panel = !enabled || !open ? null : (
    <div className="mb-2 rounded-lg border border-border bg-surface-2/60 p-2">
      <div className="mb-1.5 flex flex-wrap items-center gap-2 text-xs text-fg-muted">
        <span className="font-bold uppercase tracking-wider text-fg">Strategies on this chart</span>
        {!canDeploy && <span>{user ? "Deploy needs a broker symbol chart" : "Log in to deploy"}</span>}
        {deployMsg && <span className="text-fg-muted">{deployMsg}</span>}
      </div>
      {strategies.length === 0 ? <div className="text-xs text-fg-muted">Loading strategies…</div> : pickable(strategies, shown).length === 0 ? (
        // TPL-SCR-2: the built-in strategies are retired; templates are adopted from Strategies > Library
        <div data-chart-strategies-none className="text-xs text-fg-muted">No strategies of your own yet. Pick a template in Strategies, Library.</div>
      ) : (
        <div className="grid gap-1 md:grid-cols-2">
          {pickable(strategies, shown).map((s) => {
            const r = runs[s.id];
            const on = shown.has(s.id);
            const dep = depFor(s.id);
            const running = dep?.status === "ACTIVE";
            const incompatible = r && !("error" in r) && !r.compatible;
            const finest = s.timeframes[0];
            return (
              <div key={s.id} className={`flex items-center gap-2 rounded-md border px-2 py-1 text-xs ${on ? "border-border bg-surface-3" : "border-border"}`}>
                <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: color(s.id) }} />
                <span className="min-w-0 flex-1">
                  <span className="font-semibold text-fg" title={s.description}>{s.name}</span>
                  <span className="ml-1 text-fg-muted">{s.timeframes.join("/")}</span>
                  {on && busy.has(s.id) && <span className="ml-1 text-fg-muted">running…</span>}
                  {on && r && "error" in r && <span className="block truncate text-down" title={r.error}>{r.error}</span>}
                  {on && incompatible && (
                    <span className="block text-warn">{r.reason}
                      {onTimeframeChange && <button onClick={() => onTimeframeChange(finest)} className="ml-1 underline">switch to {finest.replace("min", "m")}</button>}
                    </span>
                  )}
                  {on && r && !("error" in r) && r.compatible && !r.last_signal && r.reason && <span className="block text-warn">{r.reason}</span>}
                  {on && r && !("error" in r) && r.compatible && r.last_signal && (
                    <span className="block text-fg-muted">
                      {r.total_trades} trades · win {formatNumber(r.win_rate, 0)}% ·{" "}
                      <b className={signClass(r.net_pnl, 0)}>{formatSignedINR(r.net_pnl)}</b>
                      {r.last_signal && r.last_signal.direction !== "NO_TRADE" && <span className="text-fg-muted"> · now {r.last_signal.direction} @ {r.last_signal.entry}</span>}
                    </span>
                  )}
                </span>
                <label className="flex items-center gap-1 text-fg-muted">Chart <Switch on={on} onChange={(v) => toggleShown(s.id, v)} title="Draw this strategy's trades on the chart" /></label>
                {canDeploy && (
                  <label className="flex items-center gap-1 text-fg-muted" title={running ? "Running (PAPER) - switch off to pause" : dep ? "Paused - switch on to resume" : "Create a PAPER deployment on this symbol"}>
                    <Rocket size={11} className={running ? "text-up" : ""} />
                    <Switch on={running} onChange={(v) => void toggleDeploy(s, v)} />
                  </label>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );

  return { open, setOpen, onCount: shown.size, markers, priceLines, shownParams, panel };
}
