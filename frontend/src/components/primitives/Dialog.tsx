import * as RD from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import type { ReactNode } from "react";
import { cx } from "./cx";
import { portalHost } from "./portalHost";

interface Base {
  open: boolean; onOpenChange: (open: boolean) => void; title: ReactNode; description?: ReactNode; children?: ReactNode; footer?: ReactNode; wide?: boolean;
  /** M75 NAV-1: where focus goes on close (the in-place host puts it back on the button that opened the panel). */
  onCloseAutoFocus?: (e: Event) => void;
  /** BOT-VISION V2: a 44 px close button on the phone (only where the phone layout check runs with the sheet open). */
  bigClose?: boolean;
  /** Owner 13 Nov (Copilot chat): a bottom sheet that takes the whole phone screen (a chat with its input pinned). */
  tall?: boolean;
  /** CEPE-1: the body is a column that fills the panel's height (a chart workspace); with `tall` it fills the phone screen. */
  fill?: boolean;
}

function Shell({ side, open, onOpenChange, title, description, children, footer, wide = false, onCloseAutoFocus, tall = false, fill = false, bigClose = false }: Base & { side?: "right" | "bottom" }) {
  const panel = side === "right"
    ? `inset-y-0 right-0 h-full w-full ${wide ? "max-w-3xl" : "max-w-md"} border-l`   // wide: a workspace side panel (M75 NAV-1)
    : side === "bottom"
      ? (tall ? "inset-x-0 bottom-0 h-dvh max-h-dvh w-full border-t" : "inset-x-0 bottom-0 max-h-[85vh] w-full rounded-t-xl border-t")
      : wide   // a workspace sheet (U9 gallery): most of the screen, scrolling inside
        ? "left-1/2 top-1/2 max-h-[90vh] w-[calc(100vw-2rem)] max-w-6xl -translate-x-1/2 -translate-y-1/2 rounded-xl border"
        : "left-1/2 top-1/2 max-h-[90vh] w-[calc(100vw-2rem)] max-w-lg -translate-x-1/2 -translate-y-1/2 rounded-xl border";   // a tall form scrolls inside; the footer stays on screen
  return (
    <RD.Root open={open} onOpenChange={onOpenChange}>
      <RD.Portal container={portalHost()}>
        <RD.Overlay className="fixed inset-0 z-40 bg-black/50" />
        <RD.Content onCloseAutoFocus={onCloseAutoFocus} className={cx("fixed z-50 flex flex-col border-border bg-surface-1 text-fg shadow-card focus:outline-none", panel)}>
          <div className="flex items-start gap-3 border-b border-border px-5 py-4">
            <div className="min-w-0 flex-1">
              <RD.Title className="text-base font-semibold text-fg">{title}</RD.Title>
              {description ? <RD.Description className="mt-1 text-sm text-fg-muted">{description}</RD.Description>
                : <RD.Description className="sr-only">{typeof title === "string" ? title : "Dialog"}</RD.Description>}
            </div>
            <RD.Close aria-label="Close" className={cx("rounded p-1 text-fg-muted hover:bg-surface-2 hover:text-fg", bigClose && "inline-flex min-h-11 min-w-11 items-center justify-center md:min-h-0 md:min-w-0")}><X size={16} /></RD.Close>
          </div>
          <div className={cx("min-h-0 flex-1 overflow-y-auto text-sm", fill ? "flex flex-col px-space-3 py-space-3 md:px-5 md:py-4" : "px-5 py-4")}>{children}</div>
          {footer && <div className="flex justify-end gap-2 border-t border-border px-5 py-3">{footer}</div>}
        </RD.Content>
      </RD.Portal>
    </RD.Root>
  );
}

/** A centred modal: focus is trapped, Escape and the overlay close it. */
export function Dialog(props: Base) { return <Shell {...props} />; }

/** A side panel (desktop) or bottom sheet (`side="bottom"`, mobile) with the same behaviour as Dialog. */
export function Sheet({ side = "right", ...props }: Base & { side?: "right" | "bottom" }) { return <Shell side={side} {...props} />; }
