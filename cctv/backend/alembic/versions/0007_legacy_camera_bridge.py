"""link a platform camera to a legacy cameras.yaml camera (additive only)

Revision ID: 0007
Revises: 0006

camera_registry.legacy_camera_id: id of a camera defined in cameras.yaml (e.g. 'cam1'). A row with this set is a "bridge":
the original KP2P/RTSP pipeline keeps owning the connection and video; the platform only reads its state and detections.
A legacy camera can be linked to at most ONE platform camera (partial unique index).
"""
from alembic import op
import sqlalchemy as sa


revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('camera_registry') as b:
        b.add_column(sa.Column('legacy_camera_id', sa.String(length=64), nullable=True))
    op.create_index('uq_camera_registry_legacy', 'camera_registry', ['legacy_camera_id'], unique=True,
                    postgresql_where=sa.text('legacy_camera_id IS NOT NULL'),
                    sqlite_where=sa.text('legacy_camera_id IS NOT NULL'))


def downgrade() -> None:
    op.drop_index('uq_camera_registry_legacy', table_name='camera_registry')
    with op.batch_alter_table('camera_registry') as b:
        b.drop_column('legacy_camera_id')
