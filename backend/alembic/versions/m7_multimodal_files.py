"""Milestone 7 generated media and file records."""
from alembic import op
import sqlalchemy as sa

revision = "m7multimodal01"
down_revision = "m5conversation01"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "generated_files",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("organization_id", sa.String(), sa.ForeignKey("organizations.id"), nullable=True),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("conversation_id", sa.String(), sa.ForeignKey("chat_conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("filename", sa.String(128), nullable=False),
        sa.Column("storage_name", sa.String(64), nullable=False, unique=True),
        sa.Column("content_type", sa.String(120), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("purpose", sa.String(24), nullable=False, server_default="export"),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_generated_files_organization_id", "generated_files", ["organization_id"])
    op.create_index("ix_generated_files_user_id", "generated_files", ["user_id"])
    op.create_index("ix_generated_files_conversation_id", "generated_files", ["conversation_id"])
    op.create_index("ix_generated_files_created_at", "generated_files", ["created_at"])


def downgrade():
    op.drop_index("ix_generated_files_created_at", table_name="generated_files")
    op.drop_index("ix_generated_files_conversation_id", table_name="generated_files")
    op.drop_index("ix_generated_files_user_id", table_name="generated_files")
    op.drop_index("ix_generated_files_organization_id", table_name="generated_files")
    op.drop_table("generated_files")
