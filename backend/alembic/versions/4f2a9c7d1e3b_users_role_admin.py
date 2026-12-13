"""users role admin

Revision ID: 4f2a9c7d1e3b
Revises: adfa6ae3c857
Create Date: 2026-12-21 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = '4f2a9c7d1e3b'
down_revision: Union[str, Sequence[str], None] = 'adfa6ae3c857'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ROLE_CHECK = op.f('ck_users_role')
_OLD_ROLES = "'viewer', 'operator'"
_NEW_ROLES = f"{_OLD_ROLES}, 'admin'"


def upgrade() -> None:
    """Allow the admin role on users."""
    op.drop_constraint(_ROLE_CHECK, 'users', type_='check')
    op.create_check_constraint(
        _ROLE_CHECK,
        'users',
        f'role IN ({_NEW_ROLES})',
    )


def downgrade() -> None:
    """Remove the admin role from the constraint.

    Existing admins are demoted to operator: the previous schema cannot represent
    them. The next startup promotes the configured bootstrap admin again.
    """
    op.execute("UPDATE users SET role = 'operator' WHERE role = 'admin'")
    op.drop_constraint(_ROLE_CHECK, 'users', type_='check')
    op.create_check_constraint(
        _ROLE_CHECK,
        'users',
        f'role IN ({_OLD_ROLES})',
    )
