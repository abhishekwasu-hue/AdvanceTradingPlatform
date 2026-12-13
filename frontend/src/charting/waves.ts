/**
 * CH-EW (owner 8 Dec): the Elliott wave drawing tools - which kinds exist, how many points each takes, and the label of
 * each point in each wave degree. A wave drawing is a drawing aid only: it states nothing and touches no order.
 *
 * Labels follow the usual Elliott degree notation (Frost & Prechter): from Grand Supercycle down to Subminuette the
 * motive waves read ((I)) (I) I (1)-circled (1) 1 (i)-circled (i) i, and the corrective letters follow the same
 * brackets, upper case down to Minor and lower case below it. "Circled" is a ring painted around the label.
 */
import type { DrawingKind } from "./drawings";

export type WaveKind = "ew_impulse" | "ew_correction" | "ew_triangle" | "ew_double" | "ew_triple";

/** The labels of the points after the start (the start itself has no label). */
export const WAVE_POINTS: Record<WaveKind, readonly string[]> = {
  ew_impulse: ["1", "2", "3", "4", "5"],
  ew_correction: ["A", "B", "C"],
  ew_triangle: ["A", "B", "C", "D", "E"],
  ew_double: ["W", "X", "Y"],
  ew_triple: ["W", "X", "Y", "X", "Z"],
};

export const WAVE_KINDS = Object.keys(WAVE_POINTS) as WaveKind[];
export const isWaveKind = (kind: DrawingKind | string | null | undefined): kind is WaveKind => !!kind && kind in WAVE_POINTS;

export type WaveDegree =
  | "grand_supercycle" | "supercycle" | "cycle" | "primary" | "intermediate" | "minor" | "minute" | "minuette" | "subminuette";

/** Largest first. `bracket`: none, (x) or ((x)); `ring`: painted inside a circle; `roman`: the motive numbers as roman
 * numerals; `lower`: lower-case letters and roman numerals. */
export const WAVE_DEGREES: readonly { id: WaveDegree; label: string; bracket: 0 | 1 | 2; ring: boolean; roman: boolean; lower: boolean }[] = [
  { id: "grand_supercycle", label: "Grand Supercycle", bracket: 2, ring: false, roman: true, lower: false },
  { id: "supercycle", label: "Supercycle", bracket: 1, ring: false, roman: true, lower: false },
  { id: "cycle", label: "Cycle", bracket: 0, ring: false, roman: true, lower: false },
  { id: "primary", label: "Primary", bracket: 0, ring: true, roman: false, lower: false },
  { id: "intermediate", label: "Intermediate", bracket: 1, ring: false, roman: false, lower: false },
  { id: "minor", label: "Minor", bracket: 0, ring: false, roman: false, lower: false },
  { id: "minute", label: "Minute", bracket: 0, ring: true, roman: true, lower: true },
  { id: "minuette", label: "Minuette", bracket: 1, ring: false, roman: true, lower: true },
  { id: "subminuette", label: "Subminuette", bracket: 0, ring: false, roman: true, lower: true },
];
export const DEFAULT_DEGREE: WaveDegree = "minor";
export const isWaveDegree = (v: unknown): v is WaveDegree => WAVE_DEGREES.some((d) => d.id === v);

/** What a wave drawing may set besides the line: its degree and whether the labels show. */
export interface WaveSettings { degree?: WaveDegree; labels?: boolean }

const ROMAN = ["I", "II", "III", "IV", "V"];

/** One point's label in a degree: the text and whether a ring is painted around it. */
export function waveLabel(raw: string, degree: WaveDegree = DEFAULT_DEGREE): { text: string; ring: boolean } {
  const d = WAVE_DEGREES.find((x) => x.id === degree) ?? WAVE_DEGREES.find((x) => x.id === DEFAULT_DEGREE)!;
  const n = Number(raw);
  let core = Number.isInteger(n) && n >= 1 && n <= 5 && d.roman ? ROMAN[n - 1] : raw;
  if (d.lower) core = core.toLowerCase();
  const text = d.bracket === 2 ? `((${core}))` : d.bracket === 1 ? `(${core})` : core;
  return { text, ring: d.ring };
}

/** The tool's name on screen and its hint. */
export const WAVE_TOOLS: readonly { kind: WaveKind; label: string; title: string }[] = [
  { kind: "ew_impulse", label: "Impulse wave", title: "Elliott impulse 1-2-3-4-5: the start, then the end of each wave (6 points)" },
  { kind: "ew_correction", label: "Correction wave", title: "Elliott correction A-B-C: the start, then A, B and C (4 points)" },
  { kind: "ew_triangle", label: "Triangle wave", title: "Elliott triangle A-B-C-D-E: the start, then A to E (6 points)" },
  { kind: "ew_double", label: "Double combination", title: "Elliott double combination W-X-Y: the start, then W, X and Y (4 points)" },
  { kind: "ew_triple", label: "Triple combination", title: "Elliott triple combination W-X-Y-X-Z: the start, then W to Z (6 points)" },
];
