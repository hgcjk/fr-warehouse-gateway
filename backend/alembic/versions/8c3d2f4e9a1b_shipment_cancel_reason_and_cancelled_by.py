"""shipment cancel reason and cancelled by

Revision ID: 8c3d2f4e9a1b
Revises: 4f2a9c7d1e3b
Create Date: 2026-12-14 14:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8c3d2f4e9a1b'
down_revision: Union[str, Sequence[str], None] = '4f2a9c7d1e3b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('shipments', sa.Column('cancel_reason', sa.String(length=200), nullable=True))
    op.add_column('shipments', sa.Column('cancelled_by', sa.String(length=64), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('shipments', 'cancelled_by')
    op.drop_column('shipments', 'cancel_reason')
