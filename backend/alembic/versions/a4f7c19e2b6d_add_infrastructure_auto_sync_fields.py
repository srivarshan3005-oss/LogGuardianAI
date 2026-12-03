"""add_infrastructure_auto_sync_fields

Phase 6 — Production Hardening and Real Infrastructure Integration.
Adds the columns automatic background infrastructure sync needs on top of
the Phase 5 schema:

  - infrastructure_connections.consecutive_failures / last_success_at /
    last_failure_at: health tracking used to detect a genuine
    failure->recovery transition (for notifications), not just the current
    snapshot status.
  - infrastructure_events.fingerprint (+ index): deterministic dedup key so
    repeated polling of an unchanged state never creates duplicate event
    rows (see app.services.infrastructure.events.record_event_if_changed).

Revision ID: a4f7c19e2b6d
Revises: c2d4e6f8a1b3
Create Date: 2026-08-09 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a4f7c19e2b6d'
down_revision: Union[str, Sequence[str], None] = 'c2d4e6f8a1b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'infrastructure_connections',
        sa.Column('consecutive_failures', sa.Integer(), nullable=False, server_default='0'),
    )
    op.add_column('infrastructure_connections', sa.Column('last_success_at', sa.DateTime(), nullable=True))
    op.add_column('infrastructure_connections', sa.Column('last_failure_at', sa.DateTime(), nullable=True))

    op.add_column('infrastructure_events', sa.Column('fingerprint', sa.String(), nullable=True))
    op.create_index(
        'ix_infra_events_org_fingerprint', 'infrastructure_events', ['organization_id', 'fingerprint'],
    )
    op.create_index(
        op.f('ix_infrastructure_events_fingerprint'), 'infrastructure_events', ['fingerprint'],
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_infrastructure_events_fingerprint'), table_name='infrastructure_events')
    op.drop_index('ix_infra_events_org_fingerprint', table_name='infrastructure_events')
    op.drop_column('infrastructure_events', 'fingerprint')

    op.drop_column('infrastructure_connections', 'last_failure_at')
    op.drop_column('infrastructure_connections', 'last_success_at')
    op.drop_column('infrastructure_connections', 'consecutive_failures')
