"""add_repository_intelligence_tables

Revision ID: 29cce5215fb6
Revises: d63d05638b4d
Create Date: 2026-08-04 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '29cce5215fb6'
down_revision: Union[str, Sequence[str], None] = 'd63d05638b4d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'file_dependencies',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('repository_id', sa.String(), nullable=True),
        sa.Column('from_file_id', sa.String(), nullable=True),
        sa.Column('to_file_id', sa.String(), nullable=True),
        sa.Column('from_path', sa.String(), nullable=False),
        sa.Column('to_path', sa.String(), nullable=True),
        sa.Column('import_raw', sa.String(), nullable=True),
        sa.Column('resolved', sa.Boolean(), nullable=True),
        sa.ForeignKeyConstraint(['repository_id'], ['repositories.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['from_file_id'], ['code_files.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['to_file_id'], ['code_files.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_file_dependencies_repository_id'), 'file_dependencies', ['repository_id'], unique=False)
    op.create_index(op.f('ix_file_dependencies_from_file_id'), 'file_dependencies', ['from_file_id'], unique=False)
    op.create_index(op.f('ix_file_dependencies_to_file_id'), 'file_dependencies', ['to_file_id'], unique=False)

    op.create_table(
        'call_edges',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('repository_id', sa.String(), nullable=True),
        sa.Column('caller_symbol_id', sa.String(), nullable=True),
        sa.Column('caller_name', sa.String(), nullable=True),
        sa.Column('callee_symbol_id', sa.String(), nullable=True),
        sa.Column('callee_name', sa.String(), nullable=True),
        sa.Column('file_id', sa.String(), nullable=True),
        sa.Column('line_number', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['repository_id'], ['repositories.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['caller_symbol_id'], ['symbols.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['callee_symbol_id'], ['symbols.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['file_id'], ['code_files.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_call_edges_repository_id'), 'call_edges', ['repository_id'], unique=False)
    op.create_index(op.f('ix_call_edges_caller_symbol_id'), 'call_edges', ['caller_symbol_id'], unique=False)
    op.create_index(op.f('ix_call_edges_callee_symbol_id'), 'call_edges', ['callee_symbol_id'], unique=False)
    op.create_index(op.f('ix_call_edges_callee_name'), 'call_edges', ['callee_name'], unique=False)
    op.create_index(op.f('ix_call_edges_file_id'), 'call_edges', ['file_id'], unique=False)

    op.create_table(
        'file_commits',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('repository_id', sa.String(), nullable=True),
        sa.Column('path', sa.String(), nullable=False),
        sa.Column('sha', sa.String(), nullable=False),
        sa.Column('author_name', sa.String(), nullable=True),
        sa.Column('author_email', sa.String(), nullable=True),
        sa.Column('message', sa.Text(), nullable=True),
        sa.Column('committed_at', sa.DateTime(), nullable=True),
        sa.Column('cached_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['repository_id'], ['repositories.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_file_commits_repository_id'), 'file_commits', ['repository_id'], unique=False)
    op.create_index(op.f('ix_file_commits_path'), 'file_commits', ['path'], unique=False)
    op.create_index(op.f('ix_file_commits_sha'), 'file_commits', ['sha'], unique=False)

    op.create_table(
        'code_embeddings',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('file_id', sa.String(), nullable=True),
        sa.Column('repository_id', sa.String(), nullable=True),
        sa.Column('vector', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('norm', sa.Float(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['file_id'], ['code_files.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['repository_id'], ['repositories.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('file_id', name='uq_code_embeddings_file_id'),
    )
    op.create_index(op.f('ix_code_embeddings_file_id'), 'code_embeddings', ['file_id'], unique=True)
    op.create_index(op.f('ix_code_embeddings_repository_id'), 'code_embeddings', ['repository_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_code_embeddings_repository_id'), table_name='code_embeddings')
    op.drop_index(op.f('ix_code_embeddings_file_id'), table_name='code_embeddings')
    op.drop_table('code_embeddings')

    op.drop_index(op.f('ix_file_commits_sha'), table_name='file_commits')
    op.drop_index(op.f('ix_file_commits_path'), table_name='file_commits')
    op.drop_index(op.f('ix_file_commits_repository_id'), table_name='file_commits')
    op.drop_table('file_commits')

    op.drop_index(op.f('ix_call_edges_file_id'), table_name='call_edges')
    op.drop_index(op.f('ix_call_edges_callee_name'), table_name='call_edges')
    op.drop_index(op.f('ix_call_edges_callee_symbol_id'), table_name='call_edges')
    op.drop_index(op.f('ix_call_edges_caller_symbol_id'), table_name='call_edges')
    op.drop_index(op.f('ix_call_edges_repository_id'), table_name='call_edges')
    op.drop_table('call_edges')

    op.drop_index(op.f('ix_file_dependencies_to_file_id'), table_name='file_dependencies')
    op.drop_index(op.f('ix_file_dependencies_from_file_id'), table_name='file_dependencies')
    op.drop_index(op.f('ix_file_dependencies_repository_id'), table_name='file_dependencies')
    op.drop_table('file_dependencies')
