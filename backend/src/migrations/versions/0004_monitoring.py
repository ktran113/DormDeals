"""request ids and failure times on jobs, real delivery, last seen

Revision ID: 0004
Revises: 0003
"""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("jobs", sa.Column("request_id", sa.String(32)))
    op.add_column("jobs", sa.Column("failed_at", sa.DateTime()))
    op.execute("UPDATE jobs SET failed_at = coalesce(locked_at, created_at) "
               "WHERE status = 'failed'")
    #old error text could quote an address
    op.execute("UPDATE jobs SET last_error = split_part(last_error, ':', 1) "
               "WHERE last_error IS NOT NULL")
    #false for everything sent so far: no mailer that delivers has existed
    op.add_column("alert_deliveries",
                  sa.Column("delivered", sa.Boolean(), nullable=False,
                            server_default=sa.false()))
    op.create_table(
        "user_activity",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"),
                  primary_key=True, autoincrement=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
    )


def downgrade():
    op.drop_table("user_activity")
    op.drop_column("alert_deliveries", "delivered")
    op.drop_column("jobs", "failed_at")
    op.drop_column("jobs", "request_id")
