"""fix_incident_fk_cascade_behavior

Revision ID: 9aa63af23e31
Revises: e8c3d7313244
Create Date: 2026-08-02 04:12:43.253170

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9aa63af23e31'
down_revision: Union[str, Sequence[str], None] = 'e8c3d7313244'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_constraint(op.f('analysis_results_incident_id_fkey'), 'analysis_results', type_='foreignkey')
    op.create_foreign_key(
        'analysis_results_incident_id_fkey', 'analysis_results', 'incidents',
        ['incident_id'], ['id'], ondelete='CASCADE',
    )
    op.drop_constraint(op.f('log_entries_incident_id_fkey'), 'log_entries', type_='foreignkey')
    op.create_foreign_key(
        'log_entries_incident_id_fkey', 'log_entries', 'incidents',
        ['incident_id'], ['id'], ondelete='SET NULL',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('log_entries_incident_id_fkey', 'log_entries', type_='foreignkey')
    op.create_foreign_key(
        'log_entries_incident_id_fkey', 'log_entries', 'incidents', ['incident_id'], ['id'],
    )
    op.drop_constraint('analysis_results_incident_id_fkey', 'analysis_results', type_='foreignkey')
    op.create_foreign_key(
        'analysis_results_incident_id_fkey', 'analysis_results', 'incidents', ['incident_id'], ['id'],
    )
