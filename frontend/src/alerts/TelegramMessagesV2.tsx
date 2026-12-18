import { useEffect, useState } from "react";
import { api } from "../api/client";
import { ApiError } from "../api/errors";
import { Card } from "../components/ui";
import { ChipV2 } from "../dashboard/CardV2";
import { Details } from "../ui/Details";
import { HOURS_HELP, HOURS_LABEL, setHoursOnly, toggleCategory, type TelegramChoice, type TelegramChoiceInput } from "./telegramMessages";

/**
 * TG-CAT (Settings → Alerts, `ui_v2` only): "Telegram messages" - one tick per kind of message, and the switch that keeps
 * Telegram to signals and entries / exits during market hours. Saves on every change. Nothing renders until Telegram is
 * connected. The server decides the labels and what counts as a trading message.
 */

const BOX = "h-5 w-5 shrink-0 accent-brand";
const ROW = "flex min-h-11 items-center gap-space-3 text-t14 text-fg";

export function TelegramMessagesBodyV2({ choice, busy, note, onToggle, onHours }: {
  choice: TelegramChoice | null; busy: boolean; note: string | null;
  onToggle: (key: string) => void; onHours: (value: boolean) => void;
}) {
  if (!choice || !choice.connected) return null;
  return (
    <Card title="Telegram messages">
      <div className="space-y-space-3" data-telegram-messages>
        <fieldset className="space-y-space-1" disabled={busy}>
          <legend className="text-t13 font-medium text-fg-muted">Send me on Telegram</legend>
          {choice.categories.map((c) => (
            <label key={c.key} className={ROW}>
              <input type="checkbox" className={BOX} checked={c.on} onChange={() => onToggle(c.key)} />
              <span className="min-w-0 flex-1 break-words">{c.label}</span>
              {c.trading && <ChipV2>Trading</ChipV2>}
            </label>
          ))}
        </fieldset>
        <label className={`${ROW} border-t border-border pt-space-3`}>
          <input type="checkbox" className={BOX} checked={choice.trading_hours_only} disabled={busy} onChange={(e) => onHours(e.target.checked)} />
          <span className="min-w-0 flex-1 break-words">{HOURS_LABEL}</span>
        </label>
        <Details id="telegram.messages.hours"><p>{HOURS_HELP}</p></Details>
        {note && <p className="text-t13 text-fg-muted" role="status">{note}</p>}
      </div>
    </Card>
  );
}

export default function TelegramMessagesV2() {
  const [choice, setChoice] = useState<TelegramChoice | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api.telegramChoice().then((c) => { if (live) setChoice(c); }, (e: unknown) => {
      if (live && !(e instanceof ApiError && (e.status === 404 || e.status === 409))) setNote("Could not load your Telegram messages. Try again later.");
    });
    return () => { live = false; };
  }, []);

  async function save(body: TelegramChoiceInput) {
    setBusy(true); setNote(null);
    try { setChoice(await api.telegramSaveChoice(body)); setNote("Saved."); }
    catch (e) { setNote(e instanceof ApiError && e.status === 409 ? "Connect Telegram first." : "Could not save. Try again."); }
    finally { setBusy(false); }
  }

  if (!choice) return note ? <p className="text-t13 text-fg-muted">{note}</p> : null;
  return <TelegramMessagesBodyV2 choice={choice} busy={busy} note={note}
    onToggle={(key) => void save(toggleCategory(choice, key))} onHours={(v) => void save(setHoursOnly(choice, v))} />;
}
