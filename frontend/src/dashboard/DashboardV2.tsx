import { useEffect, useMemo, useState } from "react";
import { Navigate, useNavigate } from "react-router";
import { useInPlace } from "../inplace/context";
import { useAuth } from "../auth/AuthContext";
import type { PageProps } from "../routes";
import GetStartedCardV2 from "../setup/GetStartedCardV2";
import { getStartedCard } from "../setup/getStarted";
import { useSetup } from "../setup/useSetup";
import { BrokerGateView, CONNECT_BROKER_PATH, SIGN_IN_PATH, useBrokerLogin } from "../ui/BrokerGate";
import { useBrokerSession, type BrokerGateState } from "../ui/brokerSession";
import { useFeatures } from "../ui/useFeatures";
import { liveHiddenFrom } from "../settings/useLiveHidden";
import { useBigText } from "../theme";
import { useColourV2 } from "../ui/colourV2";
import { useIndexSparks } from "./indexSparks";
import { useLivePushOn } from "../live/livePush";
import { useLiveStrip } from "../live/indexLtp";
import DailyRhythmCardV2 from "../rhythm/DailyRhythmCardV2";
import JournalLastGoodV2 from "../journal/JournalLastGoodV2";
import MyDayCardV2 from "./MyDayCardV2";
import { ActiveSignalsV2, OpenPositionsV2, TodaySummaryV2, type Rows } from "./BlocksV2";
import MarketStripV2 from "./MarketStripV2";
import {
  attentionRows, brokerChip, greeting, marketLabel, oiLines, positionRows, signalsToday, todayPnl, todayTiles,
  type PositionRow, type SignalRow,
} from "./model";
import { useHiddenToday } from "./dismissToday";
import NeedsAttentionV2 from "./NeedsAttentionV2";
import { dataOf, useDashboardData, type Loadable } from "./useDashboardData";
import { WeekTilesV2 } from "./WeekTilesV2";
import { PAGE_FLAGS } from "../shell/pageFlags";

/**
 * UI2-2 (UI v2 proposal §5, §8, §9; MOBILE_APP_PLAN Phase A): the v2 dashboard, "Today" - "What needs me right now?".
 * Shown only while `ui_v2` is on (the v2 shell picks it for `/`, src/shell/pagesV2.ts); with the flag off today's
 * DashboardPage renders exactly as before.
 *
 * P3 (the owner's "simple front page"): the Get started card (three steps: broker, trading bot, Telegram; src/setup) replaces
 * UI2-7's Setup chip, the same card as today's dashboard. Nothing here opens the four-step setup wizard any more (it stays
 * at Settings → Setup). M86 D2: with no broker stored the page shows the strip on the last end-of-day close (NSE's
 * files) with ONE in-place "Connect your broker for live prices" button, and the card leads its own first step.
 *
 * Order, top to bottom: greeting, Get started (until its steps are done), market strip, My day (AUD-T1, flag
 * `my_day_card`), Needs attention, the daily brief
 * (MO4, flag `daily_rhythm`: before the open / pulse / closing wrap / week, src/rhythm), Open positions, Active signals, Today. Desktop: the strip runs full width, then Needs attention and Open positions on the left (2/3) and
 * Active signals and Today on the right (1/3). Phone: one column in that order.
 *
 * Broker states (the dashboard handles them itself, so the strip still works before the day's broker login, UI-3):
 * - signed out: the sign-in page (UI-14 - no signed-out dashboard);
 * - checking: the gate's neutral placeholder; the check failed: the gate's "Try again" (fails closed);
 * - no broker stored: the gate's "Connect your broker" with one action, and nothing else (no sample data);
 * - stored, not logged in today: the dashboard, with "Log in to <Broker>" in Needs attention and the strip's levels
 *   from market memory, marked with their time;
 * - connected: the dashboard.
 * Removed from today's page (§5 "Removed or moved"): backend and worker status, the six coloured KPI tiles, the header
 * buttons, Market pulse, the OI banners card, P&L by strategy, strategy mix, exposure by symbol, running deployments,
 * the alerts list, the go-live checklist, "Engines behind this console" and the signed-out tiles.
 */

// M86 D2: "no-broker" is not blocking - the page shows the last end-of-day close in the strip with one connect button.
const BLOCKING: ReadonlySet<BrokerGateState["kind"]> = new Set(["loading", "signed-out", "unavailable"]);

/** The time, re-read every minute (the greeting and "first one expires in 8 min"). */
function useNow(stepMs = 60_000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), stepMs);
    return () => window.clearInterval(id);
  }, [stepMs]);
  return now;
}

function rowsOf<T, R>(l: Loadable<T>, map: (data: T) => { rows: R[]; total: number }): Rows<R> {
  if (l.status !== "ok") return l;
  return { status: "ok", ...map(l.data) };
}

export default function DashboardV2(_props: PageProps = {}) {
  const big = useBigText();
  const { user, loading } = useAuth();
  const features = useFeatures();
  const navigate = useNavigate();
  const inPlace = useInPlace();   // M75 NAV-6a: Connect your broker opens the broker drawer over Today
  const { state: broker, refresh: refreshBroker, rows: brokerRows } = useBrokerSession();
  const live = !!user && !BLOCKING.has(broker.kind);
  const data = useDashboardData(live);
  const login = useBrokerLogin(() => { refreshBroker(); data.reload(); });
  const now = useNow();

  const hello = greeting(now, user?.email);
  const approvalsPath = features.on("ai_copilot") ? "/copilot/watchtower" : "/notifications";
  const actions = dataOf(data.actions);
  const deployments = dataOf(data.deployments);
  const exposure = dataOf(data.exposure);
  // BSK-TRIG (owner 17 Dec): the index prices follow live ticks; the poll is the fallback.
  const liveStripRead = useLiveStrip(data.strip);
  const strip = dataOf(liveStripRead);
  // Colour v2: the strip's sparklines (real broker candles; nothing while the flag is off).
  const colour = useColourV2();
  // AUD-G2.2 (flag live_push): the lines follow the live price stream; their minute timer is only the fallback.
  const sparks = useIndexSparks(colour, strip, useLivePushOn());
  const signals = useMemo(() => signalsToday(actions, now), [actions, now]);
  const attentionKnown = data.pending.status !== "loading" && data.deployments.status !== "loading";
  const setup = useSetup(user?.id ?? null);
  const card = getStartedCard(setup.view, { role: user?.role });
  const hidden = useHiddenToday(user?.id ?? null, now);
  // Coming back to the Dashboard (the store already answered once this visit): read the setup again, so a fix made
  // elsewhere (a new AI key, Telegram connected) clears its row. The first read is the store's own.
  const { fresh: setupFresh, reload: reloadSetup } = setup;
  // eslint-disable-next-line react-hooks/exhaustive-deps -- once per Dashboard visit (and per signed-in user)
  useEffect(() => { if (setupFresh) reloadSetup(); }, [user?.id]);
  // Settings redesign D: the setup-health rows come only from the server's answer (never from the device's cache). A
  // VIEWER cannot renew the organisation's token or connect its Telegram, so they see only their own AI key and prices.
  const serverHealth = setup.fresh ? setup.view?.health ?? null : null;
  const health = serverHealth && user?.role === "VIEWER" ? serverHealth.filter((h) => h.key === "ai_key" || h.key === "data_feed") : serverHealth;
  const attention = attentionKnown ? attentionRows({
    nowMs: now, broker, brokerRows, pending: dataOf(data.pending), deployments, risk: dataOf(data.risk), exposure, unread: dataOf(data.unread),
    status: dataOf(data.status), emailVerified: user?.email_verified, liveHidden: liveHiddenFrom(features), approvalsPath,
    health, getStartedShowing: card !== null, dismissed: hidden.hidden,
  }) : null;
  const positions: Rows<PositionRow> = rowsOf(data.positions, (p) => ({ rows: positionRows(p, exposure), total: p.length }));
  const signalRows: Rows<SignalRow> = rowsOf(data.actions, () => ({ rows: signals.rows, total: signals.count }));
  const tilesLoading = data.exposure.status === "loading" && data.summary.status === "loading";

  if (!loading && !user) return <Navigate to={SIGN_IN_PATH} replace />;

  return (
    <div className="mx-auto w-full space-y-space-4 md:space-y-space-6" data-page="dashboard-v2">
      <header>
        <p className="text-t13 text-fg-muted">
          {hello.date}<span className="md:hidden"> · {hello.time}</span>
        </p>
        <h1 className="mt-px text-t20 font-semibold tracking-tight text-fg md:text-t24">{hello.hello}</h1>
      </header>

      {BLOCKING.has(broker.kind) ? (
        <BrokerGateView state={broker} onConnect={() => inPlace.open(CONNECT_BROKER_PATH)} onSignIn={() => navigate(SIGN_IN_PATH)} onRetry={refreshBroker} />
      ) : (
        <>
          {/* UI-28 (owner, 29 Oct: "what the user needs must be seen first"): with a broker, the numbers - Today's P&L
              and the market strip - open the page; the remaining setup steps follow them. */}
          <MarketStripV2 strip={liveStripRead} oi={oiLines(dataOf(data.oi))} marketText={strip ? marketLabel(strip.market, now) : null}
            broker={brokerChip(broker, brokerRows)} pnl={todayPnl(exposure)} nowMs={now} sparks={sparks}
            connect={broker.kind === "no-broker"} />
          {/* AUD-T1: My day in one card, under the market strip (flag my_day_card, off by default). */}
          {features.on("my_day_card") && <MyDayCardV2 />}
          <GetStartedCardV2 primaryNext={broker.kind === "no-broker"} />
          {/* Item 1: at the Large / Extra large text sizes the two columns start only on a wider screen (2xl). */}
          <div className={`grid grid-cols-1 gap-space-4 ${big ? "2xl:grid-cols-3 2xl:items-start 2xl:gap-space-6" : "lg:grid-cols-3 lg:items-start lg:gap-space-6"}`}>
            <div className={`min-w-0 space-y-space-4 ${big ? "2xl:col-span-2 2xl:space-y-space-6" : "lg:col-span-2 lg:space-y-space-6"}`}>
              <NeedsAttentionV2 rows={attention} loginBroker={broker.kind === "login-needed" ? broker.broker : null} login={login} onHide={hidden.hide} />
              {features.on("daily_rhythm") && <DailyRhythmCardV2 />}
              {/* P2-8 J4: his last good decision from his own journal (flag discipline_engine) */}
              {features.on("discipline_engine") && <JournalLastGoodV2 />}
              <OpenPositionsV2 data={positions} />
            </div>
            <div className={`min-w-0 space-y-space-4 ${big ? "2xl:space-y-space-6" : "lg:space-y-space-6"}`}>
              <ActiveSignalsV2 data={signalRows} readyWatch={features.on("strategy_templates")} />
              <TodaySummaryV2 tiles={todayTiles(exposure, dataOf(data.summary), dataOf(data.risk), signals)} loading={tilesLoading} />
              {/* TD-1: "Your week" as four small tiles (Sectors & indices data), not sentences. */}
              <WeekTilesV2 enabled={features.on(PAGE_FLAGS.markets ?? "markets_view")} />
            </div>
          </div>
        </>
      )}
    </div>
  );
}
