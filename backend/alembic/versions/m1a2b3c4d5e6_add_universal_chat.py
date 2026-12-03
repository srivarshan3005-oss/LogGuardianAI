"""add_universal_chat

Revision ID: m1a2b3c4d5e6
Revises: a4f7c19e2b6d
Create Date: 2026-11-25 00:00:00.000000

Milestone 1: chat_folders, chat_conversations, chat_conversation_messages.
Purely additive — no existing table or column is touched.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'm1a2b3c4d5e6'
down_revision: Union[str, Sequence[str], None] = 'a4f7c19e2b6d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'chat_folders',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('organization_id', sa.String(), nullable=True),
        sa.Column('user_id', sa.String(), nullable=False),
        sa.Column('name', sa.String(length=80), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id']),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'name', name='uq_chat_folders_user_name'),
    )
    op.create_index(op.f('ix_chat_folders_organization_id'), 'chat_folders', ['organization_id'])
    op.create_index(op.f('ix_chat_folders_user_id'), 'chat_folders', ['user_id'])

    op.create_table(
        'chat_conversations',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('organization_id', sa.String(), nullable=True),
        sa.Column('user_id', sa.String(), nullable=False),
        sa.Column('folder_id', sa.String(), nullable=True),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('title_is_custom', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('pinned', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('last_provider', sa.String(), nullable=True),
        sa.Column('last_model', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id']),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['folder_id'], ['chat_folders.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_chat_conversations_organization_id'), 'chat_conversations', ['organization_id'])
    op.create_index(op.f('ix_chat_conversations_user_id'), 'chat_conversations', ['user_id'])
    op.create_index(op.f('ix_chat_conversations_folder_id'), 'chat_conversations', ['folder_id'])
    op.create_index(op.f('ix_chat_conversations_updated_at'), 'chat_conversations', ['updated_at'])
    op.create_index('ix_chat_conversations_user_updated', 'chat_conversations', ['user_id', 'updated_at'])

    op.create_table(
        'chat_conversation_messages',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('conversation_id', sa.String(), nullable=False),
        sa.Column('role', sa.String(length=16), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False, server_default='complete'),
        sa.Column('provider', sa.String(), nullable=True),
        sa.Column('model', sa.String(), nullable=True),
        sa.Column('prompt_tokens', sa.Integer(), nullable=True),
        sa.Column('completion_tokens', sa.Integer(), nullable=True),
        sa.Column('error_kind', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['conversation_id'], ['chat_conversations.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_chat_conversation_messages_conversation_id'), 'chat_conversation_messages', ['conversation_id'])
    op.create_index(op.f('ix_chat_conversation_messages_created_at'), 'chat_conversation_messages', ['created_at'])


def downgrade() -> None:
    op.drop_table('chat_conversation_messages')
    op.drop_table('chat_conversations')
    op.drop_table('chat_folders')
