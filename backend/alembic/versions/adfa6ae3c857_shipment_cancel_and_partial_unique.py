"""shipment cancel and partial unique

Revision ID: adfa6ae3c857
Revises: 01547a2b97cf
Create Date: 2026-12-14 00:27:46.925547

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'adfa6ae3c857'
down_revision: Union[str, Sequence[str], None] = '01547a2b97cf'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ACTIVE_UNIQUE = 'uq_shipments_active_order'
_OLD_UNIQUE = op.f('uq_shipments_merchant_id_order_ref')
_STATUS_CHECK = op.f('ck_shipments_status')
_OLD_STATUSES = "'pending', 'creating', 'created', 'failed', 'unknown'"
_NEW_STATUSES = f"{_OLD_STATUSES}, 'cancelled'"


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('shipments', sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True))
    # ADR 0006: one current shipment per order, cancelled rows kept as history.
    op.drop_constraint(_OLD_UNIQUE, 'shipments', type_='unique')
    op.create_index(
        _ACTIVE_UNIQUE,
        'shipments',
        ['merchant_id', 'order_ref'],
        unique=True,
        postgresql_where=sa.text("status <> 'cancelled'"),
    )
    op.drop_constraint(_STATUS_CHECK, 'shipments', type_='check')
    op.create_check_constraint(
        _STATUS_CHECK,
        'shipments',
        f'status IN ({_NEW_STATUSES})',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        _ACTIVE_UNIQUE,
        table_name='shipments',
        postgresql_where=sa.text("status <> 'cancelled'"),
    )
    # The old schema cannot represent cancelled rows and its plain unique constraint
    # would reject the cancelled + active pair, so drop that history on downgrade.
    # Delete dependants first: their foreign keys do not cascade.
    op.execute(
        "DELETE FROM alerts WHERE shipment_id IN "
        "(SELECT id FROM shipments WHERE status = 'cancelled')"
    )
    op.execute(
        "DELETE FROM tracking_events WHERE shipment_id IN "
        "(SELECT id FROM shipments WHERE status = 'cancelled')"
    )
    op.execute("DELETE FROM shipments WHERE status = 'cancelled'")
    op.drop_constraint(_STATUS_CHECK, 'shipments', type_='check')
    op.create_check_constraint(
        _STATUS_CHECK,
        'shipments',
        f'status IN ({_OLD_STATUSES})',
    )
    op.drop_column('shipments', 'cancelled_at')
    op.create_unique_constraint(
        _OLD_UNIQUE,
        'shipments',
        ['merchant_id', 'order_ref'],
    )
