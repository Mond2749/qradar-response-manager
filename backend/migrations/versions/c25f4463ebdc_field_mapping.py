"""field_mapping

Revision ID: c25f4463ebdc
Revises: 3220cdc9ff1c
Create Date: 2026-12-13 18:03:24.918231

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c25f4463ebdc'
down_revision: Union[str, Sequence[str], None] = '3220cdc9ff1c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('extraction', sa.Column('field_mapping', sa.JSON(), server_default='{}', nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('extraction', 'field_mapping')
    # ### end Alembic commands ###
