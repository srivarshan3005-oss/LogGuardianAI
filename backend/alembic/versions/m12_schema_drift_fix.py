"""Align the database with the ORM models (indexes and a uniqueness representation).

Revision ID: m12drift01
Revises: m11plugins01

`alembic check` reported three differences between the migrated schema and the models:
  * coding_patches.organization_id had no index (model declares index=True)
  * coding_projects.created_at had no index (model declares index=True)
  * user_preferences.user_id was unique via a table constraint plus a plain index, while the model declares a unique index.
Uniqueness of user_preferences.user_id is preserved throughout: the unique index replaces the unique constraint.
"""
from alembic import op

revision = "m12drift01"
down_revision = "m11plugins01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_coding_patches_organization_id", "coding_patches", ["organization_id"])
    op.create_index("ix_coding_projects_created_at", "coding_projects", ["created_at"])
    op.drop_constraint("user_preferences_user_id_key", "user_preferences", type_="unique")
    op.drop_index("ix_user_preferences_user_id", table_name="user_preferences")
    op.create_index("ix_user_preferences_user_id", "user_preferences", ["user_id"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_user_preferences_user_id", table_name="user_preferences")
    op.create_index("ix_user_preferences_user_id", "user_preferences", ["user_id"])
    op.create_unique_constraint("user_preferences_user_id_key", "user_preferences", ["user_id"])
    op.drop_index("ix_coding_projects_created_at", table_name="coding_projects")
    op.drop_index("ix_coding_patches_organization_id", table_name="coding_patches")
