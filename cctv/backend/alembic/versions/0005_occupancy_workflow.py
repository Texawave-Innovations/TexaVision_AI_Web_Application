"""phase 5: seat occupancy workflow (additive only: new columns, indexes, one new table; no enum changes)

Revision ID: 0005
Revises: 0004
"""
from alembic import op
import sqlalchemy as sa


revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None

_ROI_CK = ("(roi_x1 IS NULL AND roi_y1 IS NULL AND roi_x2 IS NULL AND roi_y2 IS NULL) OR "
           "(roi_x1 IS NOT NULL AND roi_y1 IS NOT NULL AND roi_x2 IS NOT NULL AND roi_y2 IS NOT NULL AND "
           "roi_x1 >= 0 AND roi_y1 >= 0 AND roi_x2 <= 1 AND roi_y2 <= 1 AND roi_x1 < roi_x2 AND roi_y1 < roi_y2)")
_POLICY_CK = ("confirm_seconds >= 1 AND confirm_seconds <= 600 AND min_observations >= 1 AND "
              "pending_grace_seconds >= 0 AND pending_grace_seconds <= stale_seconds AND stale_seconds > 0 AND "
              "return_debounce_seconds >= 0 AND merge_window_seconds >= 0 AND lost_close_seconds > 0 AND "
              "min_conf_empty > 0 AND min_conf_empty <= 1 AND min_conf_occupied > 0 AND min_conf_occupied <= 1")
_OPEN_WHERE = sa.text("is_open AND event_type = 'SEAT_EMPTY_START'")


def upgrade() -> None:
    with op.batch_alter_table('workstations') as b:
        b.add_column(sa.Column('team_id', sa.Uuid(), nullable=True))
        b.create_foreign_key('fk_workstations_team_id', 'teams', ['team_id'], ['id'], ondelete='SET NULL')

    with op.batch_alter_table('seats') as b:
        for c in ('roi_x1', 'roi_y1', 'roi_x2', 'roi_y2'):
            b.add_column(sa.Column(c, sa.Float(), nullable=True))
        b.add_column(sa.Column('status_since', sa.DateTime(timezone=True), nullable=True))
        b.add_column(sa.Column('last_observed_at', sa.DateTime(timezone=True), nullable=True))
        b.create_check_constraint('ck_seats_roi_valid', _ROI_CK)

    with op.batch_alter_table('occupancy_events') as b:
        b.add_column(sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=True))
        b.add_column(sa.Column('camera_id', sa.Uuid(), nullable=True))
        b.add_column(sa.Column('end_reason', sa.String(length=32), nullable=True))
        b.add_column(sa.Column('confidence_avg', sa.Float(), nullable=True))
        b.add_column(sa.Column('reopen_count', sa.Integer(), server_default='0', nullable=False))
        b.add_column(sa.Column('notified_at', sa.DateTime(timezone=True), nullable=True))
        b.create_foreign_key('fk_occupancy_events_camera_id', 'camera_registry', ['camera_id'], ['id'], ondelete='SET NULL')
        b.create_check_constraint('ck_occupancy_events_end_reason',
                                  "end_reason IS NULL OR end_reason IN ('returned', 'observation_lost', 'seat_removed')")
    op.create_index('uq_occupancy_one_open_vacancy_per_seat', 'occupancy_events', ['seat_id'], unique=True,
                    postgresql_where=_OPEN_WHERE, sqlite_where=_OPEN_WHERE)
    op.create_index('ix_occupancy_events_org_started', 'occupancy_events', ['organization_id', 'started_at'])
    op.create_index('ix_occupancy_records_seat_detected', 'occupancy_records', ['seat_id', 'detected_at'])

    op.create_table(
        'occupancy_policies',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('organization_id', sa.Uuid(), nullable=False),
        sa.Column('confirm_seconds', sa.Float(), server_default='5', nullable=False),
        sa.Column('min_observations', sa.Integer(), server_default='3', nullable=False),
        sa.Column('pending_grace_seconds', sa.Float(), server_default='2', nullable=False),
        sa.Column('return_debounce_seconds', sa.Float(), server_default='2', nullable=False),
        sa.Column('merge_window_seconds', sa.Float(), server_default='10', nullable=False),
        sa.Column('stale_seconds', sa.Float(), server_default='3', nullable=False),
        sa.Column('lost_close_seconds', sa.Float(), server_default='30', nullable=False),
        sa.Column('min_conf_empty', sa.Float(), server_default='0.5', nullable=False),
        sa.Column('min_conf_occupied', sa.Float(), server_default='0.35', nullable=False),
        sa.Column('notify_roles', sa.String(length=255), server_default='company_admin,manager', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
        sa.CheckConstraint(_POLICY_CK, name='ck_occupancy_policies_valid'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('organization_id'),
    )
    op.create_index(op.f('ix_occupancy_policies_id'), 'occupancy_policies', ['id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_occupancy_policies_id'), table_name='occupancy_policies')
    op.drop_table('occupancy_policies')
    op.drop_index('ix_occupancy_records_seat_detected', table_name='occupancy_records')
    op.drop_index('ix_occupancy_events_org_started', table_name='occupancy_events')
    op.drop_index('uq_occupancy_one_open_vacancy_per_seat', table_name='occupancy_events')
    with op.batch_alter_table('occupancy_events') as b:
        b.drop_constraint('ck_occupancy_events_end_reason', type_='check')
        b.drop_constraint('fk_occupancy_events_camera_id', type_='foreignkey')
        for c in ('notified_at', 'reopen_count', 'confidence_avg', 'end_reason', 'camera_id', 'confirmed_at'):
            b.drop_column(c)
    with op.batch_alter_table('seats') as b:
        b.drop_constraint('ck_seats_roi_valid', type_='check')
        for c in ('last_observed_at', 'status_since', 'roi_y2', 'roi_x2', 'roi_y1', 'roi_x1'):
            b.drop_column(c)
    with op.batch_alter_table('workstations') as b:
        b.drop_constraint('fk_workstations_team_id', type_='foreignkey')
        b.drop_column('team_id')
