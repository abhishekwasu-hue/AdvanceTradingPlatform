"""Phase G1: position reconciliation as a service, and the "broker uncertain" tenant state it
governs (master prompt safety rules 8 and 18).

* `run_reconciliation` - fetch the tenant's real positions from one broker, compare them with
  every internally open TradeRecord (engine.py), write the audit rows, and *update the tenant's
  state*: zero mismatches clears `broker_uncertain_since`; mismatches (or a broker that cannot
  even be asked) set it. Used by the on-demand API route, by the worker on start-up before its
  first cycle, and by the worker every cycle while a tenant is flagged, so the block lifts by
  itself the moment the books agree.
* Phase AL (V3.1-3.5): a tenant with several broker accounts reconciles *each account against its
  own session* - `run_reconciliation(..., account=...)` compares only the LIVE trades that sit in
  that account (plus, for the broker's default account, trades recorded before accounts were
  tracked), and `reconcile_accounts` runs every account and settles the tenant flag on the joint
  result, so a position in account B is never "missing" when account A is asked.
* `mark_broker_uncertain` - called when a LIVE order FAILED (the broker call raised or timed
  out). Until reconciliation passes, `execute_signal_for_user` refuses new LIVE entries for the
  tenant; exits are never blocked (open risk is still real).
"""
import logging
from datetime import datetime, timezone
from typing import Any, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.log import write_audit_log
from app.brokers.base import BrokerInterface
from app.brokers.models import BrokerOrderStatus
from app.core.enums import NotificationSeverity, NotificationType, OrderSide
from app.db.models import BrokerAccountRecord, StrategyDeploymentRecord, Tenant, TradeRecord
from app.notifications.service import notify
from app.observability.metrics import RECONCILIATIONS
from app.reconciliation.engine import reconcile_positions
from app.reconciliation.models import ReconciliationReport, ReconciliationStatus

logger = logging.getLogger(__name__)


def broker_uncertain_reason(tenant: Optional[Tenant]) -> Optional[str]:
    """The refusal text for a new LIVE entry while the tenant is flagged, else None."""
    if tenant is None or tenant.broker_uncertain_since is None:
        return None
    since = tenant.broker_uncertain_since
    since = since if since.tzinfo else since.replace(tzinfo=timezone.utc)
    return (f"Broker state uncertain since {since.isoformat(timespec='seconds')} "
            f"({tenant.broker_uncertain_reason or 'order failed'}) - LIVE entries blocked until position reconciliation passes")


async def mark_broker_uncertain(session: AsyncSession, tenant: Tenant, reason: str, *, user_id: Optional[int] = None) -> None:
    """Flag the tenant; idempotent (the first cause is kept so the operator sees what started it)."""
    if tenant.broker_uncertain_since is not None:
        return
    tenant.broker_uncertain_since = datetime.now(timezone.utc)
    tenant.broker_uncertain_reason = reason[:500]
    await write_audit_log(session, tenant.id, user_id, "broker_uncertain_set", reason[:500])
    logger.error("Tenant %s: broker state uncertain - %s", tenant.id, reason)


async def clear_broker_uncertainty(session: AsyncSession, tenant: Tenant, detail: str, *, user_id: Optional[int] = None) -> None:
    if tenant.broker_uncertain_since is None:
        return
    tenant.broker_uncertain_since = None
    tenant.broker_uncertain_reason = None
    await write_audit_log(session, tenant.id, user_id, "broker_uncertain_cleared", detail[:500])
    logger.info("Tenant %s: broker uncertainty cleared - %s", tenant.id, detail)


async def open_trades(session: AsyncSession, tenant_id: int, *, mode: Optional[str] = None) -> List[TradeRecord]:
    query = select(TradeRecord).where(TradeRecord.tenant_id == tenant_id, TradeRecord.exit_time.is_(None))
    if mode:
        query = query.where(TradeRecord.mode == mode)
    return list(await session.scalars(query))


async def trades_in_account(
    session: AsyncSession, tenant_id: int, account: BrokerAccountRecord, *, mode: Optional[str] = "LIVE",
    include_unassigned: bool = True,
) -> List[TradeRecord]:
    """Phase AL: the open trades that sit in `account` - those recorded with its id, plus (when
    `include_unassigned`, meant for the broker's default account) trades recorded before accounts
    were tracked whose deployment trades through this broker, or that were entered by hand."""
    trades = await open_trades(session, tenant_id, mode=mode)
    assigned = [t for t in trades if t.broker_account_id == account.id]
    if not include_unassigned:
        return assigned
    unassigned = [t for t in trades if t.broker_account_id is None]
    dep_ids = {t.deployment_id for t in unassigned if t.deployment_id is not None}
    brokers = {}
    if dep_ids:
        rows = await session.scalars(select(StrategyDeploymentRecord).where(StrategyDeploymentRecord.id.in_(dep_ids)))
        brokers = {d.id: (d.broker_name or "").lower() for d in rows}
    for t in unassigned:
        dep_broker = brokers.get(t.deployment_id) if t.deployment_id is not None else None
        if dep_broker in (None, "", account.broker_name.lower()):
            assigned.append(t)
    return assigned


async def _is_default_for_broker(session: AsyncSession, account: BrokerAccountRecord) -> bool:
    rows = list(await session.scalars(select(BrokerAccountRecord).where(
        BrokerAccountRecord.tenant_id == account.tenant_id, BrokerAccountRecord.broker_name == account.broker_name)
        .order_by(BrokerAccountRecord.is_default.desc(), BrokerAccountRecord.id)))
    return bool(rows) and rows[0].id == account.id


async def _settle(
    session: AsyncSession, tenant: Tenant, label: str, mismatches: Sequence[str], *, user_id: Optional[int], source: str,
) -> None:
    """Apply one reconciliation outcome to the tenant flag: no mismatches clears it, otherwise it is set
    (idempotently) and, when newly set, raises the CRITICAL notification. Commits."""
    if not mismatches:
        await clear_broker_uncertainty(session, tenant, f"{label} reconciliation clean ({source})", user_id=user_id)
        await session.commit()
        return
    newly_flagged = tenant.broker_uncertain_since is None
    summary = "; ".join(mismatches)
    await mark_broker_uncertain(session, tenant, f"{label} reconciliation: {summary}", user_id=user_id)
    await session.commit()
    if newly_flagged:
        await notify(
            session, tenant.id, NotificationType.SYSTEM_FAILURE,
            title=f"Positions at {label} do not match the platform",
            message=(f"{len(mismatches)} mismatch(es): {summary}. New LIVE entries are blocked until the books agree - "
                     "close or record the difference, then run reconciliation again.")[:1000],
            severity=NotificationSeverity.CRITICAL, user_id=user_id,
        )


CLOSED_AT_BROKER = "Closed at the broker (found by reconciliation)"
CLOSED_AT_BROKER_SEEN = "Closed at the broker (found by reconciliation, last price seen)"
MISSING_CONFIRM_SECONDS = 120          # a second broker read this much later must still show none (operational)
_MISSING_SINCE: dict[int, datetime] = {}     # trade id -> the first read that found it gone (worker memory; a restart re-confirms)


def _missing_confirmed(legs: Sequence[TradeRecord], now: datetime) -> bool:
    """True once every leg was found gone at the broker by an earlier read at least MISSING_CONFIRM_SECONDS ago."""
    ready = True
    for trade in legs:
        first = _MISSING_SINCE.setdefault(trade.id, now)
        ready = ready and (now - first).total_seconds() >= MISSING_CONFIRM_SECONDS
    return ready
_FILLED = {"COMPLETE", "COMPLETED", "FILLED", "TRADED", "EXECUTED"}


def closing_fills(trade: TradeRecord, book: Sequence[BrokerOrderStatus]) -> list[BrokerOrderStatus]:
    """The filled orders in the broker's book that close `trade`: its symbol, the opposite side, filled, and placed at or after
    its entry (an order whose time the broker does not give proves nothing). Pure."""
    closing = OrderSide.SELL if trade.direction == "LONG" else OrderSide.BUY
    entry = trade.entry_time if trade.entry_time is None or trade.entry_time.tzinfo else trade.entry_time.replace(tzinfo=timezone.utc)
    return [o for o in book
            if o.symbol == trade.symbol and o.transaction_type == closing and (o.status or "").upper() in _FILLED
            and float(o.filled_quantity or 0) > 0 and o.average_price
            and o.placed_at is not None and entry is not None and o.placed_at >= entry]


async def book_closed_at_broker(session: AsyncSession, adapter: BrokerInterface, report: ReconciliationReport,
                                trades: Sequence[TradeRecord], *, user_id: int | None = None) -> list[int]:
    """Owner 1 Dec ("manual SENSEX trade broker madhun close kela tari AiAlgoDesk madhe LIVE disto"): a LIVE position the broker no
    longer holds (MISSING_AT_BROKER) is booked closed - nothing is sent - when the broker's order book proves how: filled
    orders on the closing side covering its whole quantity. Booked at their average fill price; the row turns MATCHED.

    Left for a person (flagged, as before) when the proof is not there: an AiAlgoDesk exit already in flight (the monitor books
    that), mixed long / short rows on the symbol, an order still working on the symbol, no closing fill in today's book (a
    close on an earlier day), or an unreadable book. Its standing protective stop, if any, is cancelled at the broker (a
    stop left behind would open a new position when it fires). Returns the ids booked."""
    from app.trading.position_monitor import close_position
    missing = [i for i in report.items if i.status == ReconciliationStatus.MISSING_AT_BROKER]
    missing_ids = {i for item in missing for i in item.internal_trade_ids}
    for trade in trades:
        if trade.id in _MISSING_SINCE and trade.id not in missing_ids:
            _MISSING_SINCE.pop(trade.id, None)           # held again (or matched): the confirmation starts over
    if not missing:
        return []
    try:
        book = list(await adapter.get_order_book())
    except Exception as exc:  # noqa: BLE001 - no proof: the row stays flagged for a person
        logger.warning("Reconciliation: order book unavailable, closed-at-broker rows left flagged: %s", exc)
        return []
    by_id = {t.id: t for t in trades}
    booked: list[int] = []
    now = datetime.now(timezone.utc)
    untracked = any(i.status == ReconciliationStatus.UNTRACKED_AT_BROKER for i in report.items)
    for item in missing:
        legs = [by_id[i] for i in item.internal_trade_ids if i in by_id and by_id[i].exit_time is None]
        if not legs or any(t.exit_order_id for t in legs) or len({t.direction for t in legs}) != 1:
            continue
        stops = {t.sl_order_id for t in legs if t.sl_order_id}
        if any(o.symbol == item.symbol and (o.status or "").upper() not in _OVER and o.order_id not in stops for o in book):
            continue                       # something still works on the symbol: not proven over
        if any(o.order_id in stops and float(o.filled_quantity or 0) > 0 for o in book):
            continue                       # AiAlgoDesk's own stop filled: the monitor books that exit, at the stop's fill
        fills = [o for o in closing_fills(min(legs, key=lambda t: t.id), book) if o.order_id not in stops]
        filled = sum(float(o.filled_quantity) for o in fills)
        reason, words = CLOSED_AT_BROKER, "from the broker's own closing fill(s)"
        if filled + 1e-9 >= sum(float(t.quantity) for t in legs):
            price: float | None = sum(float(o.average_price or 0) * float(o.filled_quantity) for o in fills) / filled
        else:
            # Owner 2 Dec ("broker position read kelya nantar AiAlgoDesk ne swatahun changes karayla pahije"): no closing fill in
            # today's book (closed on an earlier day) - the broker holding none is CONFIRMED by a second read at least
            # MISSING_CONFIRM_SECONDS later, never when the broker holds a symbol AiAlgoDesk does not know (it may be this
            # position under another name); then the record closes at the last price AiAlgoDesk saw for it, said so.
            if untracked or not _missing_confirmed(legs, now):
                continue
            price = None
            reason, words = CLOSED_AT_BROKER_SEEN, "the broker holds none (confirmed twice); priced at the last price seen"
        for trade in sorted(legs, key=lambda t: t.id):
            leg_price = price if price is not None else float(trade.mark_price or trade.entry_price)
            if trade.sl_order_id and any(o.order_id == trade.sl_order_id and (o.status or "").upper() not in _OVER for o in book):
                try:
                    await adapter.cancel_order(trade.sl_order_id)
                except Exception as exc:  # noqa: BLE001 - said in the audit; the person cancels it at the broker
                    logger.warning("Reconciliation: stop %s of trade %s not cancelled: %s", trade.sl_order_id, trade.id, exc)
                    await write_audit_log(session, trade.tenant_id, user_id, "closed_at_broker_stop_left",
                                          f"trade {trade.id}: stop {trade.sl_order_id} not cancelled ({exc})"[:500])
            outcome = await close_position(session, trade, leg_price, reason, user_id=user_id, closed_at_broker=True)
            if outcome.closed:
                booked.append(trade.id)
                _MISSING_SINCE.pop(trade.id, None)
                await write_audit_log(session, trade.tenant_id, user_id, "closed_at_broker",
                                      f"trade {trade.id} {trade.symbol}: booked at {leg_price:,.2f}; {words}")
        if all(t.exit_time is not None for t in legs):
            item.status = ReconciliationStatus.MATCHED
            item.detail = "Closed at the broker: booked" + (f" at {price:,.2f}" if price is not None else " at the last price seen")
    if booked:
        report.mismatched_count = sum(1 for i in report.items if i.status != ReconciliationStatus.MATCHED)
    return booked


RECORDED_BY_YOU = "Closed at the broker (recorded by you)"


class NotClosedAtBroker(ValueError):
    """The position cannot be recorded closed: the reason in plain words (shown as is)."""


async def record_closed_at_broker(session: AsyncSession, trade: TradeRecord, price: float, *, user_id: int | None) -> Any:
    """Owner 2 Dec: "Closed at my broker" - he closed a LIVE position in his broker app on an earlier day (today's order book
    no longer proves it, so reconciliation cannot book it). Nothing is sent: his broker is asked first, and only when it
    holds NO position on the symbol is the record booked closed at HIS exit price. A standing protective stop of it is
    cancelled at the broker (left behind it would open a new position when it fires)."""
    from app.trading.position_monitor import broker_for_trade, close_position
    if trade.mode != "LIVE" or trade.exit_time is not None:
        raise NotClosedAtBroker("Only an open LIVE position can be recorded as closed at your broker.")
    if trade.exit_order_id:
        raise NotClosedAtBroker("An exit AiAlgoDesk sent for this position is still being booked. Wait a minute, then look again.")
    if not price or price <= 0:
        raise NotClosedAtBroker("Enter the price your broker closed it at.")
    broker = await broker_for_trade(session, trade)
    if broker is None:
        raise NotClosedAtBroker("Log in to your broker first (Broker page), so AiAlgoDesk can confirm the position is gone there.")
    try:
        positions = list(await broker.get_positions())
    except Exception as exc:  # noqa: BLE001 - no proof without the broker's answer
        logger.warning("Closed at my broker: positions not read for trade %s: %s", trade.id, exc)
        raise NotClosedAtBroker("Your broker did not answer just now. Try again in a minute.") from exc
    held = sum(float(p.quantity) for p in positions if p.symbol == trade.symbol and p.quantity)
    if held:
        raise NotClosedAtBroker(f"Your broker still shows {held:g} of {trade.symbol}. Close it there first.")
    if trade.sl_order_id:
        try:
            book = list(await broker.get_order_book())
            if any(o.order_id == trade.sl_order_id and (o.status or "").upper() not in _OVER for o in book):
                await broker.cancel_order(trade.sl_order_id)
        except Exception as exc:  # noqa: BLE001 - said in the audit; he cancels it at the broker
            await write_audit_log(session, trade.tenant_id, user_id, "closed_at_broker_stop_left",
                                  f"trade {trade.id}: stop {trade.sl_order_id} not cancelled ({exc})"[:500])
    outcome = await close_position(session, trade, float(price), RECORDED_BY_YOU, user_id=user_id, closed_at_broker=True)
    if outcome.closed:
        await write_audit_log(session, trade.tenant_id, user_id, "closed_at_broker_recorded",
                              f"trade {trade.id} {trade.symbol}: broker holds none; booked at {float(price):,.2f} (his price)")
    return outcome


async def run_reconciliation(
    session: AsyncSession, tenant: Tenant, broker_name: str, adapter: BrokerInterface, *,
    user_id: Optional[int] = None, source: str = "api", live_only: bool = True,
    account: Optional[BrokerAccountRecord] = None, include_unassigned: Optional[bool] = None, settle: bool = True,
    flag_failure: bool = True,
) -> ReconciliationReport:
    """One reconciliation run for `tenant` against `broker_name`; commits. Raises whatever the
    broker raised when positions cannot be fetched - after flagging the tenant, because "cannot
    ask the broker" is exactly the uncertainty the flag exists for.

    `live_only`: compare LIVE trades only (default). PAPER positions never exist at the broker,
    so counting them as MISSING_AT_BROKER would flag every paper tenant forever.

    Phase AL: with `account`, only the trades that sit in that account are compared (`adapter` must
    be that account's session); `include_unassigned` defaults to "this is the broker's default
    account". `settle=False` records the run without touching the tenant flag, for callers that
    settle several accounts together (`reconcile_accounts`).
    """
    label = broker_name if account is None else f"{broker_name}/{account.account_label}"
    read_at = datetime.now(timezone.utc)          # the positions below are no older than this
    try:
        broker_positions = await adapter.get_positions()
    except Exception as exc:
        RECONCILIATIONS.labels(source=source, outcome="error").inc()
        await write_audit_log(session, tenant.id, user_id, "position_reconciliation_failed", f"{label}: {exc}"[:500])
        if not flag_failure:
            await session.commit()        # owner 1 Dec: the regular LIVE check's miss is retried next time, not flagged
            raise
        await mark_broker_uncertain(session, tenant, f"{label} positions unavailable: {exc}", user_id=user_id)
        await session.commit()
        await notify(
            session, tenant.id, NotificationType.SYSTEM_FAILURE,
            title=f"Failed to fetch positions from {label}", message=str(exc)[:500],
            severity=NotificationSeverity.CRITICAL, user_id=user_id,
        )
        raise

    mode = "LIVE" if live_only else None
    if account is None:
        trades = await open_trades(session, tenant.id, mode=mode)
    else:
        if include_unassigned is None:
            include_unassigned = await _is_default_for_broker(session, account)
        trades = await trades_in_account(session, tenant.id, account, mode=mode, include_unassigned=include_unassigned)
    report = reconcile_positions(label, trades, broker_positions)
    report.broker_name = broker_name
    if account is not None:
        report.account_label = account.account_label
        report.accounts = [account.account_label]
        for item in report.items:
            item.account_label = account.account_label

    for item in report.items:
        if item.status != ReconciliationStatus.MATCHED:
            await write_audit_log(
                session, tenant.id, user_id, "position_reconciliation_mismatch",
                f"{item.status.value} {item.symbol}: {item.detail}"[:500],
            )
    await write_audit_log(
        session, tenant.id, user_id, "position_reconciliation_run",
        f"{label} ({source}): {report.mismatched_count} mismatch(es) across {len(report.items)} symbol(s)",
    )
    tenant.last_reconciled_at = datetime.now(timezone.utc)
    await book_closed_at_broker(session, adapter, report, trades, user_id=user_id)
    await _note_still_open(adapter, report, trades, read_at)
    RECONCILIATIONS.labels(source=source, outcome="clean" if report.mismatched_count == 0 else "mismatch").inc()

    if not settle:
        await session.commit()
        return report
    await _settle(session, tenant, label, _mismatch_lines(report), user_id=user_id, source=source)
    return report


# Order statuses that are over (filled, or dead) - anything else is still working at the broker.
_OVER = {"COMPLETE", "COMPLETED", "FILLED", "TRADED", "EXECUTED", "REJECTED", "CANCELLED", "CANCELED", "CANCELLED AMO", "EXPIRED",
         "LAPSED"}


async def _note_still_open(adapter: BrokerInterface, report: ReconciliationReport, trades: Sequence[TradeRecord],
                           read_at: datetime) -> None:
    """Re-exit guard (per symbol, whatever the tenant-wide result): a LIVE position with a recorded exit whose symbol
    MATCHED - the broker still holds it - and has no order working on it in the book is stamped `reconciled_open_at`. That
    is the only proof that an exit order missing from the book is over (position_monitor.absent_exit_dead_reason). An
    order still working on the symbol (an exit sent without a clear answer, a circuit-locked exit) or an unreadable book
    proves nothing (a protective stop standing on it does not count).

    Round 5: a proof holds only until the next run that cannot repeat it. Every other position with a recorded exit - its
    symbol no longer matched (flat at the broker, or another quantity), an order working on it, or a book that cannot say -
    has its stamp cleared, so an old stamp never lets a replacement exit out on a position closed since (a reverse
    position)."""
    pending = [t for t in trades if t.exit_order_id]
    if not pending:
        return
    matched = {i.symbol for i in report.items if i.status == ReconciliationStatus.MATCHED}
    working: Optional[set] = None
    if any(t.symbol in matched for t in pending):
        try:
            book = await adapter.get_order_book()
        except Exception as exc:  # noqa: BLE001 - no stamp: an unreadable book cannot rule out a working exit
            logger.warning("Reconciliation: order book unavailable, no position marked still open: %s", exc)
        else:
            # A protective stop standing on the symbol is expected (another position's, or a re-armed one) and is not an exit.
            working = {o.symbol for o in book
                       if (o.status or "").upper() not in _OVER and not (o.order_type or "").upper().startswith("SL")}
    for trade in pending:
        if trade.symbol in matched and working is not None and trade.symbol not in working:
            trade.reconciled_open_at = read_at
        elif trade.reconciled_open_at is not None:
            trade.reconciled_open_at = None


async def exit_peers(session: AsyncSession, trade: TradeRecord, broker_name: str) -> List[TradeRecord]:
    """Re-exit guard round 5: the open LIVE positions on `trade`'s symbol that reconciliation compares with the same broker
    session's positions - those in `trade`'s account (Phase AL, with the broker's default account also holding trades
    recorded before accounts were tracked), or every open LIVE trade of the organisation when it has no account for this
    broker (the tenant-wide run). `trade` itself is always among them."""
    from app.accounts.service import default_account, get_account
    account: Optional[BrokerAccountRecord] = None
    if trade.broker_account_id is not None:
        account = await get_account(session, trade.tenant_id, trade.broker_account_id)
    else:
        account = await default_account(session, trade.tenant_id, broker_name)
    if account is None:
        trades = await open_trades(session, trade.tenant_id, mode="LIVE")
    else:
        trades = await trades_in_account(session, trade.tenant_id, account, mode="LIVE",
                                         include_unassigned=await _is_default_for_broker(session, account))
    peers = [t for t in trades if t.symbol == trade.symbol]
    if all(t.id != trade.id for t in peers):
        peers.append(trade)
    return peers


def _mismatch_lines(report: ReconciliationReport) -> List[str]:
    return [f"{i.status.value} {i.symbol}" + (f" [{i.account_label}]" if i.account_label else "")
            for i in report.items if i.status != ReconciliationStatus.MATCHED]


def merge_reports(broker_name: str, reports: Sequence[ReconciliationReport]) -> ReconciliationReport:
    """Phase AL: several accounts' reports as one (items keep their account label)."""
    items: List = []
    accounts: List[str] = []
    for r in reports:
        items.extend(r.items)
        accounts.extend(a for a in r.accounts if a not in accounts)
    return ReconciliationReport(
        broker_name=broker_name, checked_at=datetime.now(timezone.utc).isoformat(), items=items,
        mismatched_count=sum(r.mismatched_count for r in reports), account_label=None, accounts=accounts,
    )


async def reconcile_accounts(
    session: AsyncSession, tenant: Tenant, pairs: Iterable[Tuple[BrokerAccountRecord, BrokerInterface]], *,
    user_id: int | None = None, source: str = "worker", settle: bool = True,
) -> List[ReconciliationReport]:
    """Phase AL: reconcile every (account, its session) pair and settle the tenant flag once on the
    joint result: clean everywhere clears it, any mismatch sets it with every account's lines. An
    account whose positions cannot be fetched has already flagged the tenant inside
    `run_reconciliation`; the flag is then left standing whatever the other accounts say.
    `settle=False` (owner 1 Dec, the worker's regular check while LIVE positions are open): the runs only book what the
    broker proves closed; the tenant flag is left as it is."""
    reports: List[ReconciliationReport] = []
    failed: List[str] = []
    from app.db.savepoint import guarded
    tenant_id = tenant.id
    for account, adapter in pairs:
        label = f"{account.broker_name}/{account.account_label}"
        try:
            # Review MED-2 (ADR-0004): one savepoint per account - a SQL error in one account's run undoes that run only and
            # never leaves the shared session aborted for the tenant's square-off and monitoring.
            async with guarded(session, keep=(tenant, account)):
                reports.append(await run_reconciliation(session, tenant, account.broker_name, adapter, user_id=user_id, source=source,
                                                        account=account, settle=False, flag_failure=settle))
        except Exception as exc:  # noqa: BLE001 - flagged, audited and notified by run_reconciliation
            failed.append(label)
            logger.warning("Tenant %s: reconciliation of %s failed: %s", tenant_id, label, exc)
    if not settle or (not reports and not failed):
        return reports
    if failed:
        return reports
    label = ", ".join(sorted({f"{r.broker_name}/{r.account_label}" for r in reports}))
    mismatches: List[str] = []
    for r in reports:
        mismatches.extend(_mismatch_lines(r))
    await _settle(session, tenant, label, mismatches, user_id=user_id, source=source)
    return reports
