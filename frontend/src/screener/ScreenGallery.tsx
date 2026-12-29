/**
 * U9 TX1: the screen gallery - a left rail of methods (how a screen reasons), top chips of setup types (what it looks
 * for) and a grid of screen cards, with a search over names and definitions and the full method × setup matrix. Every
 * label, definition and count comes from the server's taxonomy (data, not code). An empty cell is shown as empty and
 * says so; nothing here ranks, scores or recommends a screen.
 *
 * Keyboard: the rail and the chips are toggle buttons (aria-pressed) in reading order; the result count is a polite
 * live region; every card's "Open" names its screen.
 *
 * U7 LG1: with the Legends library (flag `screener_legends`), a Legends screen's card carries the disclaimer and an
 * "About" button that opens its full card (LegendCard) in place of the grid; the library header (the disclaimer for
 * the people named) is shown above any grid that lists a Legends screen.
 *
 * U9 TX2: with the library tools (flag `screener_tx2`), a long screen's card also shows its generated mirror (the same
 * rules on reflected prices) - only when it has one (SCR-CLEAN: never the developer reason why not).
 *
 * SCR-CLEAN Step 1: a merged screen (a long / short twin, or one idea filed per timeframe, range or mode) is one card with
 * its settings as chips (Side: Long / Short / Both; timeframe; range; mode); Open and Try pass the picked settings.
 *
 * M94 PR-2: with the intraday pack (flag `intraday_pack`), an "Intraday" chip shows only the pack's scanners (every count
 * and the matrix follow it); each of their cards carries its settings (a reference value, the AiAlgoDesk default or Not set) and
 * the pack's footer. While the flag is off the server sends no such screen and the chip is not drawn.
 */
import { Search } from "lucide-react";
import { useMemo, useState } from "react";
import { Button, cx } from "../components/primitives";
import { InPlaceLink } from "../inplace/InPlaceLink";
import { paperBotPathFor } from "../strategyTemplates/link";
import { LegendCard } from "./LegendCard";
import type { MirrorEntry } from "./library";
import { paramValueText, unsetText, type IntradayScanner } from "./intraday";
import { cardFor, withLegendCards, type LegendCardData, type LegendsLibrary } from "./legends";
import {
  cellCount, chipCount, chosenSettings, emptyText, filterScreens, inPack, NO_FILTER, packsShown, placeText, railCount, tagLabel,
  type GalleryFilter, type ScreenSetting, type TaxAxis, type Taxonomy, type TaxScreen,
} from "./taxonomy";

export interface ScreenGalleryProps {
  taxonomy: Taxonomy;
  /** Whether this page can load the screen into the builder (a source whose builder is not here yet cannot). */
  canOpen: (screen: TaxScreen) => boolean;
  /** SCR-CLEAN: `settings` = a merged screen's picked settings (absent for a screen without any). */
  onOpen: (screen: TaxScreen, settings?: Record<string, string>) => void;
  initial?: Partial<GalleryFilter>;
  /** U7 LG1: the Legends cards (null while the flag is off - Legends screens then show no card text). */
  legends?: LegendsLibrary | null;
  /** A Legends card shown in full when the gallery opens (stories and tests). */
  initialDetail?: string | null;
  /** U9 TX2: the mirror of each long screen, by screen id (absent while `screener_tx2` is off). */
  mirrors?: Record<string, MirrorEntry>;
  /** Owner order 23 Oct (ui_v2): "Try as a scan" - open the screen and run it on the chosen universe in one tap. */
  onTry?: (screen: TaxScreen, settings?: Record<string, string>) => void;
  /** M94 PR-2: the intraday scanners' settings, by screen id (empty while `intraday_pack` is off). */
  intraday?: Record<string, IntradayScanner>;
  /** SCR-CLEAN: the picked list is F&O stocks only (a card whose scanner says what that means shows it). */
  foOnly?: boolean;
  /** TPL-SCR-2 Step 5: the screens that run a strategy card's detector -> that card ("Deploy as a bot"); empty while
   * `strategy_templates` is off. */
  cards?: Record<string, ScreenCardLink>;
}

export function ScreenGallery({ taxonomy: served, canOpen, onOpen, initial, legends = null, initialDetail = null, mirrors = {}, onTry,
  intraday = {}, foOnly = false, cards = {} }: ScreenGalleryProps) {
  // L1: a Legends screen is shown only with its card (and so its disclaimer); without the library they leave the counts too.
  const all = useMemo(() => withLegendCards(served, legends), [served, legends]);
  const [filter, setFilter] = useState<GalleryFilter>({ ...NO_FILTER, ...initial });
  // M94: a picked pack narrows everything below it (rail, chips, cards, matrix) to that source's screens
  const packs = useMemo(() => packsShown(all), [all]);
  const taxonomy = useMemo(() => inPack(all, packs.some((p) => p.id === filter.pack) ? filter.pack : null), [all, packs, filter.pack]);
  const [detail, setDetail] = useState<{ id: string; focus: boolean } | null>(initialDetail ? { id: initialDetail, focus: false } : null);
  const shown = useMemo(() => filterScreens(taxonomy, filter), [taxonomy, filter]);
  const detailCard = detail ? cardFor(legends, detail.id) : null;
  const detailScreen = detail ? taxonomy.screens.find((s) => s.id === detail.id) : undefined;
  const showsLegends = !!legends && shown.some((s) => cardFor(legends, s.id));
  // A new rail / chip / search pick closes an open Legends card, so the grid it changes is the one shown.
  const pick = (next: Partial<GalleryFilter>) => { setDetail(null); setFilter((f) => ({ ...f, ...next })); };
  const methods = taxonomy.methods;
  const setups = taxonomy.setups;

  return (
    <div className="screen-gallery" data-testid="screen-gallery">
      <nav aria-label="Method" className="screen-gallery-rail">
        <h3 className="mb-2 text-t12 font-medium text-fg-muted">Method</h3>
        <ul className="screen-gallery-rail-list">
          <li><RailItem label="All methods" count={railCount(taxonomy, null, filter)} active={filter.method === null} onClick={() => pick({ method: null })} /></li>
          {methods.map((m) => (
            <li key={m.id}>
              <RailItem axis={m} label={m.label} count={railCount(taxonomy, m.id, filter)} active={filter.method === m.id}
                        onClick={() => pick({ method: m.id })} note={m.user_built ? "Yours" : undefined} />
            </li>
          ))}
        </ul>
      </nav>

      <div className="min-w-0">
        {packs.length > 0 && (
          <div role="group" aria-label="Pack" className="mb-2 flex flex-wrap gap-1.5" data-testid="gallery-packs">
            <Chip label="All screens" count={all.total} active={!filter.pack} onClick={() => pick({ pack: null })} />
            {packs.map((p) => (
              <Chip key={p.id} label={p.label} count={p.count} active={filter.pack === p.id} onClick={() => pick({ pack: filter.pack === p.id ? null : p.id })} />
            ))}
          </div>
        )}
        <div role="group" aria-label="Setup type" className="flex flex-wrap gap-1.5">
          <Chip label="All setups" count={chipCount(taxonomy, null, filter)} active={filter.setup === null} onClick={() => pick({ setup: null })} />
          {setups.map((s) => (
            <Chip key={s.id} axis={s} label={s.label} count={chipCount(taxonomy, s.id, filter)} active={filter.setup === s.id} onClick={() => pick({ setup: s.id })} />
          ))}
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
          <label className="relative block w-full max-w-xs">
            <span className="sr-only">Search screens by name or definition</span>
            <Search aria-hidden size={14} className="pointer-events-none absolute left-2 top-1/2 -translate-y-1/2 text-fg-muted" />
            <input type="search" value={filter.query} onChange={(e) => pick({ query: e.target.value })} placeholder="Search names and definitions"
                   className="h-8 w-full rounded-control border border-border bg-surface-inset pl-7 pr-2 text-t13 text-fg placeholder:text-fg-muted/70 focus:outline-none focus:ring-2 focus:ring-brand" />
          </label>
          <p className="text-t12 text-fg-muted" aria-live="polite" aria-atomic="true" data-testid="gallery-count">
            <span className="font-mono font-tabular text-fg">{shown.length}</span> {shown.length === 1 ? "screen" : "screens"} · {placeText(taxonomy, filter)}
          </p>
        </div>

        {legends && showsLegends && !detailCard && (
          <p role="note" className="mt-3 rounded-control border border-border bg-surface-2 px-3 py-2 text-t12 text-fg" data-testid="legends-header">
            {legends.header}
          </p>
        )}

        {detailCard ? (
          <div className="mt-3">
            <LegendCard card={detailCard} focusOnMount={detail?.focus ?? false} onBack={() => setDetail(null)}
                        canOpen={!!detailScreen && canOpen(detailScreen)} onOpen={detailScreen ? () => onOpen(detailScreen) : undefined} />
          </div>
        ) : shown.length === 0 ? (
          <p className="mt-3 rounded-control border border-dashed border-border px-4 py-8 text-center text-t13 text-fg-muted" data-testid="gallery-empty">
            {emptyText(taxonomy, filter)}
          </p>
        ) : (
          <ul aria-label="Screens" className="screen-gallery-cards mt-3">
            {shown.map((s) => (
              <li key={s.id}>
                <ScreenCard taxonomy={taxonomy} screen={s} canOpen={canOpen(s)} onOpen={(set) => onOpen(s, set)}
                            onTry={onTry ? (set) => onTry(s, set) : undefined}
                            legend={cardFor(legends, s.id)} onAbout={() => setDetail({ id: s.id, focus: true })} mirror={mirrors[s.id] ?? null}
                            scanner={intraday[s.id] ?? null} sourceNote={taxonomy.source_notes?.[s.source] ?? null} foOnly={foOnly}
                            card={cards[s.id] ?? null} />
              </li>
            ))}
          </ul>
        )}

        <details className="mt-4 rounded-control border border-border">
          <summary className="cursor-pointer px-3 py-2 text-t13 text-fg focus:outline-none focus-visible:ring-2 focus-visible:ring-brand">Method × setup matrix</summary>
          <Matrix taxonomy={taxonomy} filter={filter} onPick={(method, setup) => pick({ method, setup })} />
        </details>
        <p className="mt-3 text-t12 text-fg-muted">{taxonomy.note}</p>
      </div>
    </div>
  );
}

function RailItem({ axis, label, count, active, note, onClick }: { axis?: TaxAxis; label: string; count: number; active: boolean; note?: string; onClick: () => void }) {
  return (
    <button type="button" aria-pressed={active} title={axis?.definition} onClick={onClick}
            className={cx("flex h-9 w-full items-center gap-2 rounded-control px-2 text-left text-t13 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand",
              active ? "bg-surface-2 font-medium text-fg" : "text-fg-muted hover:bg-surface-2 hover:text-fg")}>
      {axis && <span aria-hidden className="w-4 font-mono text-t12 text-fg-muted">{axis.code}</span>}
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {note && <span className="text-t12 text-fg-muted">{note}</span>}
      <Count n={count} />
    </button>
  );
}

function Chip({ axis, label, count, active, onClick }: { axis?: TaxAxis; label: string; count: number; active: boolean; onClick: () => void }) {
  return (
    <button type="button" aria-pressed={active} title={axis?.definition} onClick={onClick}
            className={cx("inline-flex h-7 items-center gap-1.5 rounded-full border px-2.5 text-t12 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand",
              active ? "border-signal bg-signal/10 text-fg" : count === 0 ? "border-dashed border-border text-fg-muted" : "border-border text-fg hover:bg-surface-2")}>
      {label}
      <Count n={count} />
    </button>
  );
}

/** A count; zero reads "0" in muted type (and "(none)" to a screen reader), never hidden. */
function Count({ n }: { n: number }) {
  return (
    <span className={cx("font-mono font-tabular text-t12", n === 0 ? "text-fg-muted/70" : "text-fg-muted")}>
      <span aria-hidden>{n}</span><span className="sr-only">{n === 0 ? "(none)" : `(${n} ${n === 1 ? "screen" : "screens"})`}</span>
    </span>
  );
}

function ScreenCard({ taxonomy, screen, canOpen, onOpen, onTry, legend, onAbout, mirror, scanner, sourceNote, foOnly, card = null }: {
  taxonomy: Taxonomy; screen: TaxScreen; canOpen: boolean; onOpen: (settings?: Record<string, string>) => void;
  onTry?: (settings?: Record<string, string>) => void; legend: LegendCardData | null; onAbout: () => void;
  mirror: MirrorEntry | null; scanner: IntradayScanner | null; sourceNote: string | null; foOnly: boolean; card?: ScreenCardLink | null;
}) {
  const [picked, setPicked] = useState<Record<string, string>>({});
  const settings = screen.settings?.length ? chosenSettings(screen, picked) : undefined;
  const method = taxonomy.methods.find((m) => m.id === screen.method);
  const setup = taxonomy.setups.find((s) => s.id === screen.setup);
  const t = screen.tags;
  return (
    <article className="flex h-full flex-col rounded-panel border border-border bg-surface-1 p-3" aria-labelledby={`screen-${screen.id}`} data-screen-id={screen.id}>
      <p className="text-t12 text-fg-muted">{method?.label ?? screen.method} → {setup?.label ?? screen.setup}</p>
      <h4 id={`screen-${screen.id}`} className="mt-1 text-t15 font-semibold text-fg">{screen.name}</h4>
      <p className="mt-1 flex-1 text-t13 text-fg-muted">{screen.definition}</p>
      {legend && <p className="mt-1 text-t12 text-fg-muted" data-testid="legend-card-disclaimer">{legend.disclaimer}</p>}
      {mirror?.text && (
        <p className="mt-1 text-t12 text-fg-muted" data-testid="screen-mirror">
          Mirror (down side): <code className="break-words font-mono text-fg">{mirror.text}</code>
        </p>
      )}
      {screen.settings?.map((s) => (
        <SettingChips key={s.key} screen={screen} setting={s} value={settings?.[s.key] ?? s.default}
                      onPick={(v) => setPicked((p) => ({ ...p, [s.key]: v }))} />
      ))}
      {foOnly && scanner?.fo_only_note && (
        <p role="note" className="mt-2 rounded-control border border-warn/40 bg-warn/10 px-2 py-1 text-t12 text-fg" data-testid="screen-fo-note">
          {scanner.fo_only_note}
        </p>
      )}
      {scanner && <ScannerSettings scanner={scanner} />}
      <ul aria-label="Tags" className="mt-2 flex flex-wrap gap-1">
        {t.timeframe_family.map((tf) => <Tag key={tf}>{tagLabel(taxonomy, "timeframe_family", tf)}</Tag>)}
        <Tag>{tagLabel(taxonomy, "direction", t.direction)}</Tag>
        {t.data_tier.map((d) => <Tag key={d} strong>{tagLabel(taxonomy, "data_tier", d)}</Tag>)}
        <Tag>{tagLabel(taxonomy, "difficulty", t.difficulty)}</Tag>
        {screen.evidence_ready && <Tag>Evidence chart</Tag>}
        {screen.fitness_available && <Tag>Fitness</Tag>}
      </ul>
      <div className="mt-3 flex items-center justify-between gap-2">
        <span className="text-t12 text-fg-muted">{tagLabel(taxonomy, "universe_default", t.universe_default)}</span>
        <div className="flex items-center gap-1">
          {legend && <Button size="sm" variant="ghost" onClick={onAbout} aria-label={`About ${screen.name}: the method, its sources and the screen`}>About</Button>}
          <Button size="sm" onClick={() => onOpen(settings)} disabled={!canOpen} aria-label={`Open ${screen.name} in the builder`}
                  reason="This screen opens in the builder soon">Open</Button>
          {onTry && canOpen && (
            <Button size="sm" variant="primary" onClick={() => onTry(settings)} aria-label={`Try ${screen.name} as a scan`} data-testid="screen-try">Try as a scan</Button>
          )}
        </div>
      </div>
      {card && atDefaults(screen, settings) && (
        <InPlaceLink to={paperBotPathFor({ template: card.template, timeframe: card.timeframe, params: card.settings })} data-testid="screen-deploy"
          aria-label={`Deploy as a bot: ${screen.name}, with the strategy ${card.name}`}
          className="mt-2 inline-flex min-h-11 flex-wrap items-center gap-x-1 rounded-control text-t13 font-semibold text-brand hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand md:min-h-8">
          <span className="whitespace-nowrap">Deploy as a bot</span> <span className="font-normal text-fg-muted">({card.name})</span>
        </InPlaceLink>
      )}
      {sourceNote && <p className="mt-2 border-t border-border pt-2 text-t12 text-fg-muted" data-testid="screen-source-note">{sourceNote}</p>}
    </article>
  );
}

/** SCR-CLEAN: one setting of a merged screen as chips (Side: green Long, red Short, neutral Both; other settings neutral). */
function SettingChips({ screen, setting, value, onPick }: { screen: TaxScreen; setting: ScreenSetting; value: string; onPick: (v: string) => void }) {
  const tone = (v: string) => (setting.key !== "side" ? "border-signal bg-signal/10" : v === "long" ? "border-up bg-up/10" : v === "short" ? "border-down bg-down/10" : "border-signal bg-signal/10");
  return (
    <div role="group" aria-label={`${setting.label} of ${screen.name}`} className="mt-2 flex flex-wrap items-center gap-1" data-testid="screen-setting" data-setting={setting.key}>
      <span className="mr-1 text-t12 text-fg-muted">{setting.label}</span>
      {setting.options.map((o) => (
        <button key={o.value} type="button" aria-pressed={value === o.value} onClick={() => onPick(o.value)} data-value={o.value}
                className={cx("inline-flex min-h-7 items-center rounded-full border px-2.5 text-t12 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand",
                  value === o.value ? cx(tone(o.value), "text-fg") : "border-border text-fg-muted hover:bg-surface-2")}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** M94: an intraday scanner's settings, folded: each one's value (a reference value, the AiAlgoDesk default or Not set). */
function ScannerSettings({ scanner }: { scanner: IntradayScanner }) {
  const unset = unsetText(scanner);
  return (
    <details className="mt-2 rounded-control border border-border" data-testid="scanner-settings">
      <summary className="cursor-pointer px-2 py-1 text-t12 text-fg focus:outline-none focus-visible:ring-2 focus-visible:ring-brand">
        Settings ({scanner.params.length}){unset && <span className="ml-1 text-warn">· {unset}</span>}
      </summary>
      <table className="w-full border-collapse text-t12">
        <caption className="sr-only">Settings of {scanner.name}: value and what it means</caption>
        <tbody>
          {scanner.params.map((p) => (
            <tr key={p.name} className="border-t border-border align-top" data-param={p.name}>
              <td className={cx("whitespace-nowrap px-2 py-1 font-mono font-tabular", p.value === null ? "text-warn" : "text-fg")}>{paramValueText(p)}</td>
              <td className="px-2 py-1 text-fg-muted">
                {p.doc}
                {p.ref && p.value !== null && <span className="block text-fg-muted/80">{p.note}</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}

function Tag({ children, strong = false }: { children: string; strong?: boolean }) {
  return <li className={cx("rounded-control border px-1.5 text-t12", strong ? "border-border bg-surface-2 text-fg" : "border-border text-fg-muted")}>{children}</li>;
}

/** Every cell of method × setup, with its count; an empty cell shows "–" and says "none" to a screen reader. */
function Matrix({ taxonomy, filter, onPick }: { taxonomy: Taxonomy; filter: GalleryFilter; onPick: (method: string, setup: string) => void }) {
  return (
    <div className="overflow-x-auto px-3 pb-3">
      <table className="w-full border-collapse text-t12">
        <caption className="sr-only">Screens filed by method (rows) and setup type (columns); {taxonomy.total} in all</caption>
        <thead>
          <tr>
            <th scope="col" className="py-1 pr-2 text-left font-medium text-fg-muted">Method</th>
            {taxonomy.setups.map((s) => (
              <th key={s.id} scope="col" title={s.label} className="px-1 py-1 text-center font-medium text-fg-muted">
                <span aria-hidden className="font-mono">{s.code}</span><span className="sr-only">{s.label}</span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {taxonomy.methods.map((m) => (
            <tr key={m.id} className="border-t border-border">
              <th scope="row" className="py-1 pr-2 text-left font-normal text-fg">{m.label}</th>
              {taxonomy.setups.map((s) => {
                const n = cellCount(taxonomy, m.id, s.id);
                const here = filter.method === m.id && filter.setup === s.id;
                return (
                  <td key={s.id} className="px-1 py-1 text-center">
                    {n === 0 ? (
                      <span data-empty-cell className="font-mono text-fg-muted/70"><span aria-hidden>–</span><span className="sr-only">none</span></span>
                    ) : (
                      <button type="button" aria-pressed={here} onClick={() => onPick(m.id, s.id)} aria-label={`${m.label}, ${s.label}: ${n} ${n === 1 ? "screen" : "screens"}`}
                              className={cx("min-w-6 rounded-control px-1 font-mono font-tabular focus:outline-none focus-visible:ring-2 focus-visible:ring-brand",
                                here ? "bg-signal/15 text-fg" : "text-fg hover:bg-surface-2")}>{n}</button>
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-t12 text-fg-muted">
        Columns: {taxonomy.setups.map((s) => `${s.code} ${s.label}`).join(" · ")}
      </p>
    </div>
  );
}

/** TPL-SCR-2 Step 5: a screen's card, as the server matched it (the same detector calls). */
export interface ScreenCardLink { template: string; name: string; settings: Record<string, string>; sides: "long" | "short" | "both"; timeframe: string | null }

/** The card was matched on the screen's own definition: a picked setting other than the Side changes the detector, so the
 * bot link shows only while those settings are at their defaults. */
export function atDefaults(screen: Pick<TaxScreen, "settings">, settings: Record<string, string> | undefined): boolean {
  return !(screen.settings ?? []).some((s) => s.key !== "side" && (settings?.[s.key] ?? s.default) !== s.default);
}
