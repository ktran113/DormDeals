"""saved searches and alert deliveries

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def fk(name, target, ondelete, **options):
    return sa.Column(name, sa.Integer(), sa.ForeignKey(target, ondelete=ondelete), **options)


def upgrade():
    op.create_table(
        "saved_searches",
        sa.Column("id", sa.Integer(), primary_key=True),
        fk("user_id", "users.id", "CASCADE", nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("embedding", Vector(768), nullable=False),
        sa.Column("max_price_cents", sa.Integer()),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("length(name) <= 100", name="ck_saved_searches_name"),
        sa.CheckConstraint("max_price_cents >= 0 AND max_price_cents <= 1000000",
                           name="ck_saved_searches_price"),
    )
    op.create_index("ix_saved_searches_user_id", "saved_searches", ["user_id"])

    op.create_table(
        "alert_deliveries",
        sa.Column("id", sa.Integer(), primary_key=True),
        fk("user_id", "users.id", "CASCADE", nullable=False),
        fk("saved_search_id", "saved_searches.id", "SET NULL"),
        fk("listing_id", "listings.id", "SET NULL"),
        sa.Column("status", sa.String(), nullable=False, server_default="queued"),
        sa.Column("reserved_at", sa.DateTime()),
        sa.Column("sent_at", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("status IN ('queued', 'sending', 'sent', 'skipped', 'failed')",
                           name="ck_alert_deliveries_status"),
        sa.UniqueConstraint("saved_search_id", "listing_id", name="uq_alert_deliveries_search"),
        sa.UniqueConstraint("user_id", "listing_id", name="uq_alert_deliveries_user"),
    )
    op.create_index("ix_alert_deliveries_user_reserved", "alert_deliveries",
                    ["user_id", "reserved_at"])

    op.add_column("jobs", sa.Column("delivery_id", sa.Integer()))
    op.create_foreign_key("fk_jobs_delivery_id", "jobs", "alert_deliveries",
                          ["delivery_id"], ["id"], ondelete="CASCADE")


def downgrade():
    op.execute("DELETE FROM jobs WHERE kind = 'send_alert'")
    op.drop_column("jobs", "delivery_id")
    op.drop_table("alert_deliveries")
    op.drop_table("saved_searches")
