"""Add indexes for run listing and audit paging."""
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = depends_on = None


def upgrade():
    # Run lists filter by status and order by recency; audit pages sort by created_at.
    op.create_index("ix_evaluation_runs_status_created_at", "evaluation_runs", ["status", "created_at"])
    op.create_index("ix_security_audits_created_at", "security_audits", ["created_at"])


def downgrade():
    op.drop_index("ix_security_audits_created_at", table_name="security_audits")
    op.drop_index("ix_evaluation_runs_status_created_at", table_name="evaluation_runs")
