"""add_infrastructure_intelligence

Revision ID: c2d4e6f8a1b3
Revises: 6615b07120c1
Create Date: 2026-08-08 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'c2d4e6f8a1b3'
down_revision: Union[str, Sequence[str], None] = '6615b07120c1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'infrastructure_connections',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('organization_id', sa.String(), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('connection_type', sa.String(), nullable=False),
        sa.Column('config', postgresql.JSONB(), nullable=True),
        sa.Column('encrypted_secret', sa.Text(), nullable=True),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('status_detail', sa.Text(), nullable=True),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.Column('last_checked_at', sa.DateTime(), nullable=True),
        sa.Column('created_by_user_id', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id']),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        op.f('ix_infrastructure_connections_organization_id'),
        'infrastructure_connections', ['organization_id'], unique=False,
    )
    op.create_index(
        op.f('ix_infrastructure_connections_connection_type'),
        'infrastructure_connections', ['connection_type'], unique=False,
    )
    op.create_index(
        'ix_infra_connections_org_type',
        'infrastructure_connections', ['organization_id', 'connection_type'], unique=False,
    )

    op.create_table(
        'infrastructure_events',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('organization_id', sa.String(), nullable=False),
        sa.Column('connection_id', sa.String(), nullable=True),
        sa.Column('source', sa.String(), nullable=False),
        sa.Column('event_type', sa.String(), nullable=False),
        sa.Column('severity', sa.String(), nullable=False),
        sa.Column('status', sa.String(), nullable=True),
        sa.Column('repository_id', sa.String(), nullable=True),
        sa.Column('environment', sa.String(), nullable=True),
        sa.Column('service', sa.String(), nullable=True),
        sa.Column('resource', sa.String(), nullable=True),
        sa.Column('namespace', sa.String(), nullable=True),
        sa.Column('commit_sha', sa.String(), nullable=True),
        sa.Column('branch', sa.String(), nullable=True),
        sa.Column('message', sa.Text(), nullable=True),
        sa.Column('event_metadata', postgresql.JSONB(), nullable=True),
        sa.Column('occurred_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id']),
        sa.ForeignKeyConstraint(['connection_id'], ['infrastructure_connections.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['repository_id'], ['repositories.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        op.f('ix_infrastructure_events_organization_id'),
        'infrastructure_events', ['organization_id'], unique=False,
    )
    op.create_index(
        op.f('ix_infrastructure_events_connection_id'),
        'infrastructure_events', ['connection_id'], unique=False,
    )
    op.create_index(
        op.f('ix_infrastructure_events_source'),
        'infrastructure_events', ['source'], unique=False,
    )
    op.create_index(
        op.f('ix_infrastructure_events_event_type'),
        'infrastructure_events', ['event_type'], unique=False,
    )
    op.create_index(
        op.f('ix_infrastructure_events_repository_id'),
        'infrastructure_events', ['repository_id'], unique=False,
    )
    op.create_index(
        op.f('ix_infrastructure_events_commit_sha'),
        'infrastructure_events', ['commit_sha'], unique=False,
    )
    op.create_index(
        op.f('ix_infrastructure_events_occurred_at'),
        'infrastructure_events', ['occurred_at'], unique=False,
    )
    op.create_index(
        'ix_infra_events_org_occurred',
        'infrastructure_events', ['organization_id', 'occurred_at'], unique=False,
    )
    op.create_index(
        'ix_infra_events_org_type',
        'infrastructure_events', ['organization_id', 'event_type'], unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_infra_events_org_type', table_name='infrastructure_events')
    op.drop_index('ix_infra_events_org_occurred', table_name='infrastructure_events')
    op.drop_index(op.f('ix_infrastructure_events_occurred_at'), table_name='infrastructure_events')
    op.drop_index(op.f('ix_infrastructure_events_commit_sha'), table_name='infrastructure_events')
    op.drop_index(op.f('ix_infrastructure_events_repository_id'), table_name='infrastructure_events')
    op.drop_index(op.f('ix_infrastructure_events_event_type'), table_name='infrastructure_events')
    op.drop_index(op.f('ix_infrastructure_events_source'), table_name='infrastructure_events')
    op.drop_index(op.f('ix_infrastructure_events_connection_id'), table_name='infrastructure_events')
    op.drop_index(op.f('ix_infrastructure_events_organization_id'), table_name='infrastructure_events')
    op.drop_table('infrastructure_events')

    op.drop_index('ix_infra_connections_org_type', table_name='infrastructure_connections')
    op.drop_index(op.f('ix_infrastructure_connections_connection_type'), table_name='infrastructure_connections')
    op.drop_index(op.f('ix_infrastructure_connections_organization_id'), table_name='infrastructure_connections')
    op.drop_table('infrastructure_connections')
