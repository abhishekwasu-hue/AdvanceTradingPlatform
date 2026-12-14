import { useEffect, useState, type RefObject } from "react";

/** The parts of an element's box the on-screen check reads. */
export interface Box { top: number; left: number; bottom: number; right: number; width: number; height: number }

/** True when a box of real size lies in the window, or within `margin` px of it. A zero-size box (a hidden tab, a
 * panel not laid out yet) is off screen. Pure. */
export function boxOnScreen(box: Box, viewWidth: number, viewHeight: number, margin = 0): boolean {
  if (!(box.width > 0) || !(box.height > 0)) return false;
  return box.bottom >= -margin && box.right >= -margin && box.top <= viewHeight + margin && box.left <= viewWidth + margin;
}

/**
 * True while the element is on screen (or within `margin` px of it). UI2-4d (the Multi-chart cells) used the browser's
 * IntersectionObserver alone and started false until it answered. Owner order LIVE-CHART (3): a visible chart is never
 * held as off screen - the element's own box decides at once and again whenever it changes size (a docked panel opened
 * or resized, a layout that sized the element after the observer started), and an observer answer that says "not
 * intersecting" for a box that is in the window does not pause it. Without IntersectionObserver: always true.
 */
export function useOnScreen(ref: RefObject<HTMLElement | null>, margin = 64): boolean {
  const [on, setOn] = useState(() => typeof IntersectionObserver === "undefined");
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof IntersectionObserver === "undefined") return undefined;
    return watchOnScreen(el, setOn, margin, {
      view: () => ({ width: window.innerWidth, height: window.innerHeight }),
      io: (cb, options) => new IntersectionObserver(cb, options),
      ro: typeof ResizeObserver === "function" ? (cb) => new ResizeObserver(cb) : null,
    });
  }, [ref, margin]);
  return on;
}

/** The browser parts `watchOnScreen` uses (tests pass fakes). */
export interface OnScreenEnv {
  view: () => { width: number; height: number };
  io: (cb: (entries: { isIntersecting: boolean; boundingClientRect: Box }[]) => void, options: { rootMargin: string }) => { observe: (el: Element) => void; disconnect: () => void };
  ro: ((cb: () => void) => { observe: (el: Element) => void; disconnect: () => void }) | null;
}

/** Reports `el` on / off screen through `set` (the rule above) until the returned stop is called. */
export function watchOnScreen(el: Element, set: (on: boolean) => void, margin: number, env: OnScreenEnv): () => void {
  const inWindow = (box: Box) => { const v = env.view(); return boxOnScreen(box, v.width, v.height, margin); };
  const check = () => set(inWindow(el.getBoundingClientRect()));
  check();
  const io = env.io((entries) => {
    const last = entries[entries.length - 1];
    if (last) set(last.isIntersecting || inWindow(last.boundingClientRect));
  }, { rootMargin: `${margin}px` });
  io.observe(el);
  const ro = env.ro?.(check) ?? null;
  ro?.observe(el);
  return () => { io.disconnect(); ro?.disconnect(); };
}
