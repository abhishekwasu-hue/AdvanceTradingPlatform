/** AMW-BOT B6: the AMW A1 bot page's address (v2 only, in the Trading bot area) and its flag. A tiny module on purpose: the
 * shell's address map (shell/aliases.ts, read by App.tsx with `ui_v2` off too) imports it, so it must not pull the page in. */
export const AMW_BOT_ADDRESS = "/deployments/amw-a1";
export const AMW_BOT_FLAG = "amw_a1_bot";
