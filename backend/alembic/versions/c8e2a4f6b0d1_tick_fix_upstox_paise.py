"""TICK-FIX (owner order): the stored Upstox instrument rows carry their tick size in rupees, not paise.

Upstox's instrument file gives `tick_size` in PAISE (NIFTY options 5.0 = Rs 0.05, NIFTY FUT 10.0 = Rs 0.10, a stock option
under Rs 250 1.0 = Rs 0.01, USDINR 0.25 = Rs 0.0025), and the master stored it as is. The rule, for `instruments` rows with
broker 'upstox' only (every such row came from that file):

* tick_size > 0.05 -> tick_size / 100. Rows at exactly 0.05 are the parser's own fallback for a row with no tick (indices),
  already rupees; no paise value is at or below 0.05 (the smallest is 0.25, a currency contract).
* the same sanity guard as app/instruments/ticks.py: on NSE / BSE / NFO / BFO an option, or a future on an index, above
  Rs 1 after the division, or any row below Rs 0.0025, gets Rs 0.05 (none expected; kept for parity with the loader).

Every changed row is recorded in `instruments_tick_fix_backup` (id, old value, new value). Downgrade puts the old value back
on each row that still holds the value this upgrade wrote (a row the new loader re-synced since is already in rupees and is
left alone - the previous release reads any value) and drops the backup table. No other table stores a contract tick from
a broker file: `instrument_master_versions` has no writer.

Revision ID: c8e2a4f6b0d1
Revises: f1a3c5e7b9d2
"""
import sqlalchemy as sa

from alembic import op

revision = 'c8e2a4f6b0d1'
down_revision = 'f1a3c5e7b9d2'
branch_labels = None
depends_on = None
ROLLBACK_SAFE = True     # Z11
ROLLBACK_SAFE_REASON = ("a data fix only: instruments.tick_size keeps its type and the previous release reads it as a plain "
                        "number (now the correct rupee tick); the backup table is new and the previous release never reads it")

BACKUP = 'instruments_tick_fix_backup'


def upgrade() -> None:
    op.create_table(
        BACKUP,
        sa.Column('instrument_id', sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column('old_tick_size', sa.Float(), nullable=False),
        sa.Column('new_tick_size', sa.Float(), nullable=False),
    )
    op.execute(
        "INSERT INTO instruments_tick_fix_backup (instrument_id, old_tick_size, new_tick_size) "
        "SELECT id, tick_size, CASE "
        "WHEN exchange IN ('NSE', 'BSE', 'NFO', 'BFO') AND tick_size / 100.0 > 1.0 AND (instrument_type IN ('CE', 'PE') "
        "OR (instrument_type = 'FUT' AND underlying IN ('NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'NIFTYNXT50', "
        "'SENSEX', 'BANKEX'))) THEN 0.05 "
        "WHEN exchange IN ('NSE', 'BSE', 'NFO', 'BFO') AND tick_size / 100.0 < 0.0025 THEN 0.05 "
        "ELSE tick_size / 100.0 END "
        "FROM instruments WHERE broker = 'upstox' AND tick_size > 0.05"
    )
    op.execute(
        "UPDATE instruments SET tick_size = (SELECT b.new_tick_size FROM instruments_tick_fix_backup b "
        "WHERE b.instrument_id = instruments.id) "
        "WHERE id IN (SELECT instrument_id FROM instruments_tick_fix_backup)"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE instruments SET tick_size = (SELECT b.old_tick_size FROM instruments_tick_fix_backup b "
        "WHERE b.instrument_id = instruments.id) "
        "WHERE EXISTS (SELECT 1 FROM instruments_tick_fix_backup b2 WHERE b2.instrument_id = instruments.id "
        "AND b2.new_tick_size = instruments.tick_size AND instruments.broker = 'upstox')"
    )
    op.drop_table(BACKUP)
