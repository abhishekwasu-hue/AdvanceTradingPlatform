import { describe, expect, it } from "vitest";

/**
 * Owner order (10 Dec): the product is AiAlgoDesk; the word "ATP" is not used anywhere a user can see it.
 * Allowed: an exact stored value "ATP" (a setting / source code kept for old rows) and the X-ATP-* webhook header names
 * (renamed later with backward-compatible headers - OPEN_QUESTIONS BR-Q2).
 */
const ALL = import.meta.glob<string>(["../**/*.ts", "../**/*.tsx", "!../**/*.test.*", "!../stories/**"],
  { query: "?raw", import: "default", eager: true });

const ALLOWED = [/["'`]ATP["'`]/g, /X-ATP-[A-Za-z-]+/g];

export function brandHits(src: string): string[] {
  const out: string[] = [];
  src.split("\n").forEach((line, i) => {
    let rest = line;
    for (const re of ALLOWED) rest = rest.replace(re, "");
    if (/\bATP\b/.test(rest)) out.push(`${i + 1}: ${line.trim().slice(0, 120)}`);
  });
  return out;
}

describe("brand name", () => {
  it("finds a stray ATP and allows the stored value and header names", () => {
    expect(brandHits('const a = "Made by ATP";')).toHaveLength(1);
    expect(brandHits('source: "ATP", h = "X-ATP-Signature"')).toEqual([]);
  });

  it("no source file says ATP", () => {
    const bad = Object.entries(ALL).flatMap(([path, src]) => brandHits(src).map((h) => `${path}:${h}`));
    expect(bad).toEqual([]);
  });
});
