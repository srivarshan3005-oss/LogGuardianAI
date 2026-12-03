"""Merge the pre-existing workflow/workspace and multimodal migration heads.

Milestone 8 did not add a migration, and the supplied Milestone 8 archive
contains two independent Alembic heads. This merge revision is intentionally
schema-neutral and makes future upgrades deterministic without touching data.
"""
revision = "m9merge01"
down_revision = ("b7c2e4a91f30", "m7multimodal01")
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
