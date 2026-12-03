import { Bot, ChevronRight } from "lucide-react";
import { useEffect, useState } from "react";
import { CARD } from "../dashboard/CardV2";
import { InPlaceLink } from "../inplace/InPlaceLink";
import { Chip } from "../ui/Chip";
import { PaperBadge, LiveBadge } from "../ui/PaperBadge";
import { AMW_BOT_ADDRESS, STATE_WORD, amwBotApi, type BotPage } from "./model";

/**
 * AMW-BOT B6: the AMW A1 bot's one row on the Trading bot page - its state, Paper / Live, how many settings it still needs
 * and how many signals it has - opening its own page. Shown only when the server says the bot is open for this
 * organisation (a failed or closed read shows nothing).
 */
export function AmwBotLinkView({ page }: { page: BotPage }) {
  const state = STATE_WORD[page.status.state];
  const needs = page.status.needs.length;
  return (
    <InPlaceLink to={AMW_BOT_ADDRESS} data-amw-bot-link
      className={`${CARD} flex min-h-11 min-w-0 items-center gap-space-3 p-space-4 transition-colors duration-fast hover:bg-surface-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand`}>
      <Bot size={20} aria-hidden className="shrink-0 text-brand" />
      <span className="min-w-0 flex-1">
        <span className="flex flex-wrap items-center gap-space-2">
          <span className="text-t15 font-semibold text-fg">AMW A1 bot</span>
          <Chip tone={state.tone} variant="meaning">{state.word}</Chip>
          {page.settings.mode === "LIVE" ? <LiveBadge /> : <PaperBadge />}
        </span>
        <span className="mt-space-1 block text-t13 text-fg-muted tabular-nums">
          Signals {page.signals.length}
          {needs > 0 && <span className="text-warn"> · Needs your setting: {needs}</span>}
        </span>
      </span>
      <ChevronRight size={18} aria-hidden className="shrink-0 text-fg-muted" />
    </InPlaceLink>
  );
}

export function AmwBotLinkCardV2() {
  const [page, setPage] = useState<BotPage | null>(null);
  useEffect(() => {
    let live = true;
    amwBotApi.read().then((p) => { if (live) setPage(p); }, () => { /* intentional: no card when it cannot be read */ });
    return () => { live = false; };
  }, []);
  if (!page || !page.available) return null;
  return <AmwBotLinkView page={page} />;
}
