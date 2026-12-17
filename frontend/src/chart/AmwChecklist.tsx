import { cx } from "../components/primitives/cx";
import { CHECK_MARK, type AmwCheck } from "./amwReading";

/**
 * AMW-CHECK (owner DECISIONS CHK-Q1..Q3): the engine's checklist C1-C28 behind a collapsed "Checklist" section (the
 * summary "Checklist: N of M pass" stays visible), each item with its state coloured by meaning (pass: up colour, fail:
 * down colour, n/a: muted) and its one line of evidence; and plan B - the counter-trend plan from a book setup - on its
 * own line, set apart from plan A. Information only: nothing here places, blocks or changes an order.
 */

const FOCUS = "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand";
const TONE = { pass: "text-up", fail: "text-down", na: "text-fg-muted" } as const;

export function AmwChecklist({ check, className }: { check: AmwCheck; className?: string }) {
  return (
    <details data-testid="amw-checklist" className={cx("text-t12 text-fg-muted", className)}>
      <summary className={cx("cursor-pointer", FOCUS)}><span data-testid="amw-checklist-summary" className="text-fg">{check.summary}</span></summary>
      <ul className="mt-space-1 flex flex-col gap-space-1">
        {check.items.map((x) => (
          <li key={x.id} data-check={x.id} data-state={x.state} className="flex min-w-0 gap-space-2">
            <span className="w-8 shrink-0 font-tabular text-fg">{x.id}</span>
            <span className={cx("w-8 shrink-0 font-semibold", TONE[x.state])}>{CHECK_MARK[x.state]}</span>
            <span className="min-w-0 break-words">{x.text}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}

export function AmwPlanBLine({ text, className }: { text: string; className?: string }) {
  return (
    <p data-testid="amw-plan-b" className={cx("min-w-0 break-words border-l-2 border-subtle pl-space-2 text-t12 text-fg", className)}>
      <span className="font-semibold">Plan B</span> · {text}
    </p>
  );
}
