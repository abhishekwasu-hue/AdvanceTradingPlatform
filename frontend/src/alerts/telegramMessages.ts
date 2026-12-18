/** TG-CAT: Settings → Alerts → "Telegram messages" - the kinds of message that go to Telegram (pure helpers). */

export interface TelegramCategory { key: string; label: string; on: boolean; trading: boolean }
export interface TelegramChoice { connected: boolean; categories: TelegramCategory[]; trading_hours_only: boolean }
export interface TelegramChoiceInput { categories: string[]; trading_hours_only: boolean }

export const HOURS_LABEL = "During market hours: only signals and entries / exits";
export const HOURS_HELP = "Other messages wait in the app's Notifications. Emergency messages always come.";

/** The PUT body for the choice as it stands. */
export function choiceBody(c: TelegramChoice): TelegramChoiceInput {
  return { categories: c.categories.filter((k) => k.on).map((k) => k.key), trading_hours_only: c.trading_hours_only };
}

/** The PUT body after the user ticks or unticks one category. */
export function toggleCategory(c: TelegramChoice, key: string): TelegramChoiceInput {
  const next = { ...c, categories: c.categories.map((k) => (k.key === key ? { ...k, on: !k.on } : k)) };
  return choiceBody(next);
}

/** The PUT body after the market-hours switch changes. */
export function setHoursOnly(c: TelegramChoice, value: boolean): TelegramChoiceInput {
  return { ...choiceBody(c), trading_hours_only: value };
}
