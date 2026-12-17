import { errorSentence } from "../api/errors";
import { useState } from "react";
import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { Card } from "../components/ui";
import type { NotificationEntry, NotificationSeverity, VisionReportsResponse } from "../types";
import { VisionReportView } from "../components/VisionReportPanel";
import VisionDailyReview from "../components/VisionDailyReview";
import { byNotification, single } from "../components/visionReport";
import { PageHeader, SkeletonRows, Tabs } from "../components/primitives";
import { EmptyStateV2 } from "../dashboard/CardV2";
import { AlertRulesPanel } from "../components/AlertRulesPanel";
import { useDeepLinkTarget } from "../utils/useDeepLinkTarget";
import { useNotificationReads } from "../live/useNotificationReads";
import { formatDateTimeIST } from "../ui/format";
import { notificationEventWords } from "../ui/notificationWords";
import { AskAiAbout } from "../copilot/AskAiAbout";
import { InPlaceLink } from "../inplace/InPlaceLink";
import { copilotToolPath } from "../inplace/copilotPaths";

function severityClasses(severity: NotificationSeverity): string {
  switch (severity) {
    case "CRITICAL":
      return "border-down/40 text-down";
    case "WARNING":
      return "border-warn/40 text-warn";
    default:
      return "border-info/40 text-info";
  }
}

export default function NotificationsPage() {
  const { user, loading: authLoading } = useAuth();
  const [notifications, setNotifications] = useState<NotificationEntry[]>([]);
  // PW3: a push opens /notifications?n=<id> - that notification is scrolled to and outlined.
  const target = useDeepLinkTarget("n", "notification", notifications.length > 0);
  const [error, setError] = useState<string | null>(null);
  // M63 I-7: false until the feed's first answer (or failure) - placeholder rows, never "No notifications" before it.
  const [loaded, setLoaded] = useState(false);
  const [tab, setTab] = useState("feed");
  // BYOK-V3: the caller's own Vision reports on their scan alerts and their daily review. Null while the flags are off
  // (the API answers 404) - then nothing about Vision is shown.
  const [scanVision, setScanVision] = useState<VisionReportsResponse | null>(null);
  const [dailyVision, setDailyVision] = useState<VisionReportsResponse | null>(null);

  // REV-1 M3: a new alert or Mark read re-reads only the feed (src/live/useNotificationReads.ts).
  const { refresh, refreshFeed } = useNotificationReads(!!user, {
    setNotifications: (rows) => { setNotifications(rows); setLoaded(true); },
    setError: (e) => { setError(errorSentence(e)); setLoaded(true); }, setScanVision, setDailyVision,
  });

  async function markRead(id: number) {
    try {
      await api.markNotificationRead(id);
      refreshFeed();
    } catch (e) {
      setError(errorSentence(e));
    }
  }

  async function markAllRead() {
    try {
      await api.markAllNotificationsRead();
      refreshFeed();
    } catch (e) {
      setError(errorSentence(e));
    }
  }

  if (authLoading) return null;

  if (!user) {
    return (
      <div className="space-y-4">
        <PageHeader title="Notifications" />
        <Card>
          <p className="text-sm text-fg-muted">Log in from the Account tab to see your account's notification feed.</p>
        </Card>
      </div>
    );
  }

  const unreadCount = notifications.filter((n) => !n.read).length;
  // Review LOW-2: byNotification is empty while the in-app channel is off (Telegram may still carry the report).
  const scanReports = byNotification(scanVision);
  const feed = (
      <Card className="mt-3">
        {!loaded ? (
          <SkeletonRows rows={3} label="Loading your notifications" />
        ) : notifications.length === 0 ? (
          <EmptyStateV2 text="No notifications yet." />
        ) : (
          <div className="space-y-2">
            {notifications.map((n) => (
              <div
                key={n.id}
                id={`notification-${n.id}`}
                className={`rounded border px-3 py-2 ${n.read ? "border-border opacity-80" : "border-border bg-surface-2/50"} ${target === n.id ? "ring-2 ring-brand" : ""}`}
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="flex min-w-0 flex-wrap items-center gap-2">
                    <span className={`rounded border px-1.5 py-0.5 text-xs font-semibold uppercase ${severityClasses(n.severity)}`}>
                      {n.severity}
                    </span>
                    <span className="text-xs text-fg-muted" data-event-kind>{notificationEventWords(n.event_type)}</span>
                  </div>
                  <span className="shrink-0 text-xs text-fg-muted whitespace-nowrap">{formatDateTimeIST(n.created_at)}</span>
                </div>
                <div className="mt-1 text-sm font-medium text-fg">{n.title}</div>
                {/* CLOSE-MSG: a position close message is one line per leg / value - its lines are kept, as Telegram shows them. */}
                {n.message && <div className="mt-0.5 whitespace-pre-line break-words text-xs text-fg-muted">{n.message}</div>}
                {scanVision && scanVision.in_app && scanReports.has(n.id) && (
                  <div className="mt-1.5"><VisionReportView resp={single(scanVision, scanReports.get(n.id)!)} onChanged={refresh} /></div>
                )}
                {/* M72 PR-7: a Copilot watch card opens the Copilot beside the page with his own position / signal. */}
                {n.ask && (
                  <div className="mt-1.5"><AskAiAbout ctx={{ page: "notifications", symbol: n.ask.symbol, object: n.ask.object }} label="Ask why" /></div>
                )}
                {/* M76 MP-11: a workspace watch card opens the Copilot's chart workspace in place (no navigation away). */}
                {n.open_here && (
                  <div className="mt-1.5"><InPlaceLink to={copilotToolPath("read", n.open_here.symbol)} data-open-here
                    className="inline-flex min-h-11 items-center text-xs font-semibold text-brand hover:underline md:min-h-0">Open here</InPlaceLink></div>
                )}
                {/* STREAM-ALERT: "Live prices stopped - broker login expired - Log in again" opens the Broker page. */}
                {n.open_path === "/broker" && (
                  <div className="mt-1.5"><InPlaceLink to="/broker" data-open-broker
                    className="inline-flex min-h-11 items-center text-xs font-semibold text-brand hover:underline md:min-h-0">Log in again</InPlaceLink></div>
                )}
                {!n.read && (
                  <button
                    onClick={() => markRead(n.id)}
                    className="mt-1.5 text-xs text-brand hover:underline"
                  >
                    Mark read
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </Card>
  );

  return (
    <div className="space-y-4">
      <div className="flex items-start justify-between">
        <PageHeader title="Notifications" description="Entries, exits, rejections, broker disconnects, risk/daily-loss limit breaches, emergency exits, and system failures - shared across your account." />
        {unreadCount > 0 && (
          <button
            onClick={markAllRead}
            className="rounded border border-border hover:bg-surface-2 text-fg px-3 py-1.5 text-xs shrink-0"
          >
            Mark all read ({unreadCount})
          </button>
        )}
      </div>

      {error && <div className="text-sm text-down">{error}</div>}

      <Tabs value={tab} onChange={setTab} items={[
        { value: "feed", label: loaded ? `Feed (${notifications.length})` : "Feed", content: feed },
        { value: "rules", label: "Rules & delivery", content: <div className="pt-3"><AlertRulesPanel /></div> },
        ...(dailyVision && dailyVision.in_app ? [{ value: "vision-daily", label: "Vision daily review",
                                                   content: <Card className="mt-3"><VisionDailyReview resp={dailyVision} onChanged={refresh} /></Card> }] : []),
      ]} />
    </div>
  );
}
