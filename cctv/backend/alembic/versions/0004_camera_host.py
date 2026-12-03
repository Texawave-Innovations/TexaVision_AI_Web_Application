"""phase 4: camera host (IP or DNS name) column (additive only)

Revision ID: 0004
Revises: 0003
"""
from alembic import op
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('camera_registry') as b:
        b.add_column(sa.Column('host', sa.String(length=253), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('camera_registry') as b:
        b.drop_column('host')
