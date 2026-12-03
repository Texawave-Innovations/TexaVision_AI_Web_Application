"""phase 4: camera integration columns and encrypted credentials (additive only)

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa


revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None

_CAMERA_COLS = ('consecutive_failures', 'last_error', 'last_seen_at', 'last_checked_at', 'onvif_profile_token',
                'stream_url_path', 'rtsp_tls', 'channel', 'device_type')


def upgrade() -> None:
    with op.batch_alter_table('camera_registry') as b:
        b.add_column(sa.Column('device_type', sa.String(length=10), server_default='camera', nullable=False))
        b.add_column(sa.Column('channel', sa.Integer(), server_default='1', nullable=False))
        b.add_column(sa.Column('rtsp_tls', sa.Boolean(), server_default=sa.false(), nullable=False))
        b.add_column(sa.Column('stream_url_path', sa.String(length=255), nullable=True))
        b.add_column(sa.Column('onvif_profile_token', sa.String(length=100), nullable=True))
        b.add_column(sa.Column('last_checked_at', sa.DateTime(timezone=True), nullable=True))
        b.add_column(sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=True))
        b.add_column(sa.Column('last_error', sa.String(length=500), nullable=True))
        b.add_column(sa.Column('consecutive_failures', sa.Integer(), server_default='0', nullable=False))
    with op.batch_alter_table('camera_credentials') as b:
        b.add_column(sa.Column('password_encrypted', sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('camera_credentials') as b:
        b.drop_column('password_encrypted')
    with op.batch_alter_table('camera_registry') as b:
        for c in _CAMERA_COLS:
            b.drop_column(c)
