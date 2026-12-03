"""Milestone 4 coding project tables (additive)."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "m4coding0001"
down_revision = "m2b3c4d5e6f7"
branch_labels = None
depends_on = None

def upgrade():
    j = postgresql.JSONB()
    op.create_table("coding_projects",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("organization_id", sa.String(), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("owner_user_id", sa.String(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("original_archive", sa.String(128), nullable=False),
        sa.Column("workspace_name", sa.String(128), nullable=False),
        sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("analysis", j, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(), nullable=True))
    op.create_index("ix_coding_projects_organization_id","coding_projects",["organization_id"])
    op.create_index("ix_coding_projects_owner_user_id","coding_projects",["owner_user_id"])
    op.create_table("coding_project_versions",
        sa.Column("id",sa.String(),primary_key=True),
        sa.Column("project_id",sa.String(),sa.ForeignKey("coding_projects.id",ondelete="CASCADE"),nullable=False),
        sa.Column("version",sa.Integer(),nullable=False),
        sa.Column("workspace_name",sa.String(128),nullable=False),
        sa.Column("manifest",j,nullable=False),
        sa.Column("created_by",sa.String(),sa.ForeignKey("users.id"),nullable=False),
        sa.Column("reason",sa.String(255),nullable=False),
        sa.Column("created_at",sa.DateTime()),
        sa.UniqueConstraint("project_id","version",name="uq_coding_project_version"))
    op.create_index("ix_coding_project_versions_project_id","coding_project_versions",["project_id"])
    op.create_table("coding_checkpoints",
        sa.Column("id",sa.String(),primary_key=True),sa.Column("project_id",sa.String(),sa.ForeignKey("coding_projects.id",ondelete="CASCADE"),nullable=False),
        sa.Column("version",sa.Integer(),nullable=False),sa.Column("manifest",j,nullable=False),sa.Column("repair_id",sa.String()),
        sa.Column("test_results",j,nullable=False),sa.Column("created_by",sa.String(),sa.ForeignKey("users.id"),nullable=False),sa.Column("created_at",sa.DateTime()))
    op.create_index("ix_coding_checkpoints_project_id","coding_checkpoints",["project_id"])
    op.create_table("coding_findings",
        sa.Column("id",sa.String(),primary_key=True),sa.Column("project_id",sa.String(),sa.ForeignKey("coding_projects.id",ondelete="CASCADE"),nullable=False),
        sa.Column("organization_id",sa.String(),sa.ForeignKey("organizations.id"),nullable=False),sa.Column("file_path",sa.String(1024),nullable=False),
        sa.Column("line_number",sa.Integer()),sa.Column("category",sa.String(32),nullable=False),sa.Column("severity",sa.String(16),nullable=False),
        sa.Column("description",sa.Text(),nullable=False),sa.Column("root_cause",sa.Text(),nullable=False),sa.Column("evidence",sa.Text(),nullable=False),
        sa.Column("suggested_fix",sa.Text(),nullable=False),sa.Column("verification_status",sa.String(32),nullable=False),sa.Column("confirmed",sa.Boolean(),nullable=False),sa.Column("created_at",sa.DateTime()))
    op.create_index("ix_coding_findings_project_id","coding_findings",["project_id"])
    op.create_index("ix_coding_findings_organization_id","coding_findings",["organization_id"])
    op.create_table("coding_executions",
        sa.Column("id",sa.String(),primary_key=True),sa.Column("project_id",sa.String(),sa.ForeignKey("coding_projects.id",ondelete="CASCADE"),nullable=False),
        sa.Column("organization_id",sa.String(),sa.ForeignKey("organizations.id"),nullable=False),sa.Column("version",sa.Integer(),nullable=False),
        sa.Column("command_id",sa.String(64),nullable=False),sa.Column("ecosystem",sa.String(32),nullable=False),sa.Column("status",sa.String(24),nullable=False),
        sa.Column("exit_code",sa.Integer()),sa.Column("stdout",sa.Text(),nullable=False),sa.Column("stderr",sa.Text(),nullable=False),sa.Column("output_truncated",sa.Boolean(),nullable=False),
        sa.Column("duration_ms",sa.Integer()),sa.Column("sandbox_config",j,nullable=False),sa.Column("started_at",sa.DateTime()),sa.Column("finished_at",sa.DateTime()))
    op.create_index("ix_coding_executions_project_id","coding_executions",["project_id"])
    op.create_index("ix_coding_executions_organization_id","coding_executions",["organization_id"])
    op.create_table("coding_patches",
        sa.Column("id",sa.String(),primary_key=True),sa.Column("project_id",sa.String(),sa.ForeignKey("coding_projects.id",ondelete="CASCADE"),nullable=False),
        sa.Column("organization_id",sa.String(),sa.ForeignKey("organizations.id"),nullable=False),sa.Column("base_version",sa.Integer(),nullable=False),
        sa.Column("unified_diff",sa.Text(),nullable=False),sa.Column("status",sa.String(24),nullable=False),sa.Column("validation",j,nullable=False),
        sa.Column("approved_by",sa.String(),sa.ForeignKey("users.id")),sa.Column("created_at",sa.DateTime()))
    op.create_index("ix_coding_patches_project_id","coding_patches",["project_id"])
    op.create_table("coding_repairs",
        sa.Column("id",sa.String(),primary_key=True),sa.Column("project_id",sa.String(),sa.ForeignKey("coding_projects.id",ondelete="CASCADE"),nullable=False),
        sa.Column("organization_id",sa.String(),sa.ForeignKey("organizations.id"),nullable=False),sa.Column("patch_id",sa.String(),sa.ForeignKey("coding_patches.id")),
        sa.Column("baseline_execution_id",sa.String(),sa.ForeignKey("coding_executions.id")),sa.Column("verification_execution_id",sa.String(),sa.ForeignKey("coding_executions.id")),
        sa.Column("status",sa.String(24),nullable=False),sa.Column("summary",sa.Text(),nullable=False),sa.Column("created_by",sa.String(),sa.ForeignKey("users.id"),nullable=False),sa.Column("created_at",sa.DateTime()))
    op.create_index("ix_coding_repairs_project_id","coding_repairs",["project_id"])
    op.create_index("ix_coding_repairs_organization_id","coding_repairs",["organization_id"])

def downgrade():
    for table in ("coding_repairs","coding_patches","coding_executions","coding_findings","coding_checkpoints","coding_project_versions","coding_projects"):
        op.drop_table(table)
