"""phase 6A: notification/analytics foundations (additive only: new columns, indexes and two new tables; no enum changes)

Adds: organizations.timezone; notifications.dedupe_key/attempts/next_attempt_at/rule_id (+ de-duplication, listing and
pending-delivery indexes); notification_preferences; alert_rules; a partial unique index that allows only one ACTIVE
notification template per (organization, event type, channel).

Existing rows are NOT modified: every new column is nullable or has a server default, nothing is backfilled, nothing is
dropped or renamed, and no enum type is touched.

Revision ID: 0006
Revises: 0005
"""
from alembic import op
import sqlalchemy as sa


revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None

_PENDING = sa.text("status = 'PENDING'")
_HAS_KEY = sa.text("dedupe_key IS NOT NULL")
_ACTIVE = sa.text("is_active")
_RULE_SCOPE_CK = ("(CASE WHEN camera_id IS NULL THEN 0 ELSE 1 END + CASE WHEN workstation_id IS NULL THEN 0 ELSE 1 END + "
                  "CASE WHEN seat_id IS NULL THEN 0 ELSE 1 END + CASE WHEN team_id IS NULL THEN 0 ELSE 1 END) <= 1")


def upgrade() -> None:
    # 1. organization timezone (existing organizations become 'UTC' through the server default)
    with op.batch_alter_table('organizations') as b:
        b.add_column(sa.Column('timezone', sa.String(length=64), server_default='UTC', nullable=False))

    # 2. alert_rules (created before notifications.rule_id references it)
    op.create_table(
        'alert_rules',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('organization_id', sa.Uuid(), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('event_type', sa.String(length=50), nullable=False),
        sa.Column('camera_id', sa.Uuid(), nullable=True),
        sa.Column('workstation_id', sa.Uuid(), nullable=True),
        sa.Column('seat_id', sa.Uuid(), nullable=True),
        sa.Column('team_id', sa.Uuid(), nullable=True),
        sa.Column('threshold_seconds', sa.Integer(), nullable=True),
        sa.Column('recipient_roles', sa.String(length=255), server_default='company_admin,manager', nullable=False),
        sa.Column('channels', sa.String(length=64), server_default='in_app', nullable=False),
        sa.Column('cooldown_seconds', sa.Integer(), server_default='900', nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
        sa.CheckConstraint("event_type IN ('seat_vacant', 'seat_vacant_long', 'camera_offline')", name='ck_alert_rules_event_type'),
        sa.CheckConstraint(_RULE_SCOPE_CK, name='ck_alert_rules_single_scope'),
        sa.CheckConstraint('threshold_seconds IS NULL OR (threshold_seconds >= 1 AND threshold_seconds <= 604800)',
                           name='ck_alert_rules_threshold_range'),
        sa.CheckConstraint("event_type <> 'seat_vacant_long' OR threshold_seconds IS NOT NULL",
                           name='ck_alert_rules_long_needs_threshold'),
        sa.CheckConstraint('cooldown_seconds >= 0 AND cooldown_seconds <= 604800', name='ck_alert_rules_cooldown_range'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['camera_id'], ['camera_registry.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['workstation_id'], ['workstations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['seat_id'], ['seats.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['team_id'], ['teams.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('organization_id', 'name', name='uq_alert_rules_org_name'),
    )
    op.create_index(op.f('ix_alert_rules_id'), 'alert_rules', ['id'], unique=False)
    op.create_index(op.f('ix_alert_rules_organization_id'), 'alert_rules', ['organization_id'], unique=False)
    op.create_index('ix_alert_rules_org_active_type', 'alert_rules', ['organization_id', 'is_active', 'event_type'])

    # 3. notification_preferences
    op.create_table(
        'notification_preferences',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('organization_id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('event_type', sa.String(length=100), nullable=False),
        sa.Column('in_app', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('email', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('organization_id', 'user_id', 'event_type', name='uq_notification_preferences_user_event'),
    )
    op.create_index(op.f('ix_notification_preferences_id'), 'notification_preferences', ['id'], unique=False)
    op.create_index(op.f('ix_notification_preferences_organization_id'), 'notification_preferences', ['organization_id'], unique=False)
    op.create_index(op.f('ix_notification_preferences_user_id'), 'notification_preferences', ['user_id'], unique=False)

    # 4. notifications: de-duplication, retry and rule-reference fields (all nullable / defaulted; existing rows untouched)
    with op.batch_alter_table('notifications') as b:
        b.add_column(sa.Column('dedupe_key', sa.String(length=255), nullable=True))
        b.add_column(sa.Column('attempts', sa.Integer(), server_default='0', nullable=False))
        b.add_column(sa.Column('next_attempt_at', sa.DateTime(timezone=True), nullable=True))
        b.add_column(sa.Column('rule_id', sa.Uuid(), nullable=True))
        b.create_foreign_key('fk_notifications_rule_id', 'alert_rules', ['rule_id'], ['id'], ondelete='SET NULL')
        b.create_check_constraint('ck_notifications_attempts_nonneg', 'attempts >= 0')
    op.create_index('uq_notifications_dedupe', 'notifications', ['organization_id', 'user_id', 'channel', 'dedupe_key'],
                    unique=True, postgresql_where=_HAS_KEY, sqlite_where=_HAS_KEY)
    op.create_index('ix_notifications_user_created', 'notifications', ['user_id', 'created_at'])
    op.create_index('ix_notifications_pending_due', 'notifications', ['next_attempt_at'],
                    postgresql_where=_PENDING, sqlite_where=_PENDING)

    # 5. only one ACTIVE template per (organization, event type, channel)  (the table is empty today)
    op.create_index('uq_notification_templates_active', 'notification_templates', ['organization_id', 'event_type', 'channel'],
                    unique=True, postgresql_where=_ACTIVE, sqlite_where=_ACTIVE)


def downgrade() -> None:
    op.drop_index('uq_notification_templates_active', table_name='notification_templates')
    op.drop_index('ix_notifications_pending_due', table_name='notifications')
    op.drop_index('ix_notifications_user_created', table_name='notifications')
    op.drop_index('uq_notifications_dedupe', table_name='notifications')
    with op.batch_alter_table('notifications') as b:
        b.drop_constraint('ck_notifications_attempts_nonneg', type_='check')
        b.drop_constraint('fk_notifications_rule_id', type_='foreignkey')
        for c in ('rule_id', 'next_attempt_at', 'attempts', 'dedupe_key'):
            b.drop_column(c)
    op.drop_index(op.f('ix_notification_preferences_user_id'), table_name='notification_preferences')
    op.drop_index(op.f('ix_notification_preferences_organization_id'), table_name='notification_preferences')
    op.drop_index(op.f('ix_notification_preferences_id'), table_name='notification_preferences')
    op.drop_table('notification_preferences')
    op.drop_index('ix_alert_rules_org_active_type', table_name='alert_rules')
    op.drop_index(op.f('ix_alert_rules_organization_id'), table_name='alert_rules')
    op.drop_index(op.f('ix_alert_rules_id'), table_name='alert_rules')
    op.drop_table('alert_rules')
    with op.batch_alter_table('organizations') as b:
        b.drop_column('timezone')
