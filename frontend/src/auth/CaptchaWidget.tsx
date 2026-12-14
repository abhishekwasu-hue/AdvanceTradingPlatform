import { useEffect, useRef } from "react";

/**
 * Sign-up access order (S7): the CAPTCHA on "Create account" and "Request access" - shown only when the server says
 * one is required (GET /auth/sign-up-open `captcha`: the provider and its PUBLIC site key). Loads the provider's own
 * script once (Cloudflare Turnstile or hCaptcha, explicit render) and hands the token up; an expired token is cleared.
 * The site's Content-Security-Policy must allow the provider's script and frame before CAPTCHA_SITE_KEY is set.
 * CAPTCHA order: nothing is loaded while no site key is set up (this component is not rendered then); a token is single
 * use, so the parent remounts it (a new `key`) after every attempt.
 */
export interface CaptchaConfig { provider: string; site_key: string }

const SCRIPTS: Record<string, { src: string; global: "turnstile" | "hcaptcha" }> = {
  turnstile: { src: "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit", global: "turnstile" },
  hcaptcha: { src: "https://js.hcaptcha.com/1/api.js?render=explicit", global: "hcaptcha" },
};

interface RenderApi { render: (el: HTMLElement, opts: Record<string, unknown>) => unknown }

function loadScript(src: string): Promise<void> {
  return new Promise((resolve, reject) => {
    const existing = document.querySelector<HTMLScriptElement>(`script[src="${src}"]`);
    if (existing) {
      if (existing.dataset.loaded) resolve();
      else existing.addEventListener("load", () => resolve());
      return;
    }
    const script = document.createElement("script");
    script.src = src;
    script.async = true;
    script.addEventListener("load", () => { script.dataset.loaded = "1"; resolve(); });
    script.addEventListener("error", () => reject(new Error("captcha script")));
    document.head.appendChild(script);
  });
}

export default function CaptchaWidget({ config, onToken }: { config: CaptchaConfig; onToken: (token: string | null) => void }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const spec = SCRIPTS[config.provider];
    if (!spec || !box.current) return;
    let live = true;
    loadScript(spec.src).then(() => {
      const api = (window as unknown as Record<string, RenderApi | undefined>)[spec.global];
      if (!live || !api || !box.current) return;
      api.render(box.current, {
        sitekey: config.site_key,
        // The normal widget is 300 px wide; on a narrow phone card the compact one (150 px) fits without overflow.
        size: box.current.clientWidth < 300 ? "compact" : "normal",
        callback: (token: string) => onToken(token),
        "expired-callback": () => onToken(null),
        "error-callback": () => onToken(null),
      });
    }).catch(() => onToken(null));
    return () => { live = false; };
  }, [config.provider, config.site_key, onToken]);   // onToken: a state setter (stable)
  return <div ref={box} data-captcha={config.provider} className="min-h-16" />;
}
