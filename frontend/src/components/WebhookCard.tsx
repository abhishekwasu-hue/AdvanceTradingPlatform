import { errorSentence } from "../api/errors";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { WebhookTokenResponse } from "../types";
import { Card } from "./ui";
import { Details } from "../ui/Details";

/** The TradingView webhook (moved from Settings' broker area to Settings -> Integrations in P2b, unchanged). */
export default function WebhookCard() {
  const [webhook, setWebhook] = useState<WebhookTokenResponse | null>(null);
  const [copied, setCopied] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.getWebhookToken().then(setWebhook).catch((e) => setError(errorSentence(e)));
  }, []);

  async function copy() {
    if (!webhook?.webhook_url) return;
    try {
      await navigator.clipboard.writeText(new URL(webhook.webhook_url, window.location.origin).toString());
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // intentional: clipboard unavailable - the URL is still shown in the input for manual copy
    }
  }

  async function rotate() {
    setBusy(true);
    setError(null);
    try {
      setWebhook(await api.rotateWebhookToken());
      setMessage("Webhook URL rotated - update it in TradingView's alert settings.");
    } catch (e) {
      setError(errorSentence(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="TradingView webhook">
      <Details id="settings.tradingview-webhook" className="mt-0 mb-3">
        <p className="text-sm text-fg-muted">
          JSON body: <code className="text-xs">{"{ strategy_id, symbol, direction, entry, stop_loss, target1, target2?, alert_id? }"}</code>
        </p>
      </Details>
      {webhook && !webhook.webhook_url && (
        <p className="text-xs text-fg-muted mb-2">
          Press <b>Rotate</b> for a new URL - it is shown once.
        </p>
      )}
      {webhook && (
        <div className="space-y-2">
          {webhook.webhook_url && (
            <div className="flex gap-2">
              <input
                readOnly
                className="flex-1 rounded bg-surface-2 border border-border px-2 py-1.5 text-xs font-mono"
                value={new URL(webhook.webhook_url, window.location.origin).toString()}
                onFocus={(e) => e.target.select()}
              />
              <button onClick={copy} className="rounded border border-border hover:bg-surface-2 text-fg px-3 py-1.5 text-xs shrink-0">
                {copied ? "Copied!" : "Copy"}
              </button>
            </div>
          )}
          <button onClick={rotate} disabled={busy} className="text-xs text-fg-muted hover:text-fg hover:underline disabled:opacity-50">
            {webhook.webhook_url ? "Rotate URL (invalidates the old one)" : "Rotate: issue a new webhook URL (owner)"}
          </button>
        </div>
      )}
      {error && <div className="mt-2 text-sm text-down">{error}</div>}
      {message && <div className="mt-2 text-sm text-up">{message}</div>}
    </Card>
  );
}
