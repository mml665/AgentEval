"""Persist ordinary reviews and execution-derived regression drafts."""
from alembic import op
import sqlalchemy as sa

revision = "0012"
down_revision = "0011"
branch_labels = depends_on = None


def upgrade():
    op.create_table('human_reviews',
        sa.Column('id',sa.String(36),primary_key=True),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False),
        sa.Column('project_id',sa.String(36),sa.ForeignKey('projects.id'),nullable=False),
        sa.Column('execution_id',sa.String(36),sa.ForeignKey('case_executions.id'),nullable=False),
        sa.Column('batch_id',sa.String(36),sa.ForeignKey('grading_batches.id'),nullable=False),
        sa.Column('actor_key',sa.String(),nullable=False),sa.Column('actor',sa.JSON(),nullable=False),
        sa.Column('request_key',sa.String(),nullable=False),sa.Column('request_hash',sa.String(),nullable=False),
        sa.Column('revision',sa.Integer(),nullable=False),sa.Column('status',sa.String(),nullable=False),
        sa.Column('verdict',sa.String(),nullable=False),sa.Column('reason',sa.String(),nullable=False),
        sa.Column('category',sa.String(),nullable=False),sa.Column('origin',sa.String(),nullable=False),
        sa.Column('review_type',sa.String(),nullable=False),sa.Column('parent_review_ids',sa.JSON(),nullable=False),
        sa.UniqueConstraint('actor_key','request_key'))
    op.create_table('regression_drafts',
        sa.Column('id',sa.String(36),primary_key=True),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False),
        sa.Column('project_id',sa.String(36),sa.ForeignKey('projects.id'),nullable=False),
        sa.Column('execution_id',sa.String(36),sa.ForeignKey('case_executions.id'),nullable=False),
        sa.Column('batch_id',sa.String(36),sa.ForeignKey('grading_batches.id'),nullable=False),
        sa.Column('owner_key',sa.String(),nullable=False),sa.Column('revision',sa.Integer(),nullable=False),
        sa.Column('payload',sa.JSON(),nullable=False),sa.Column('events',sa.JSON(),nullable=False),
        sa.Column('issue_id',sa.String(36),sa.ForeignKey('quality_issues.id'),nullable=True),
        sa.Column('published_version_id',sa.String(36),sa.ForeignKey('benchmark_versions.id'),nullable=True),
        sa.Column('retest_run_id',sa.String(36),sa.ForeignKey('evaluation_runs.id'),nullable=True),
        sa.Column('comparison_id',sa.String(36),sa.ForeignKey('regression_reports.id'),nullable=True),
        sa.UniqueConstraint('execution_id','batch_id','owner_key'))
    for table,columns in [('human_reviews',['project_id','execution_id','batch_id']),('regression_drafts',['project_id'])]:
        for column in columns: op.create_index(f'ix_{table}_{column}',table,[column])


def downgrade():
    op.drop_table('regression_drafts')
    op.drop_table('human_reviews')
