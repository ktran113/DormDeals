"""student listings, email verification, jobs and reports

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def user_fk(name, **options):
    return sa.Column(name, sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"),
                     **options)


def listing_fk():
    return sa.Column("listing_id", sa.Integer(),
                     sa.ForeignKey("listings.id", ondelete="CASCADE"), nullable=False)


def upgrade():
    op.create_table(
        "user_verifications",
        user_fk("user_id", primary_key=True, autoincrement=False),
        sa.Column("email", sa.String(), nullable=False, unique=True),
        sa.Column("verified_at", sa.DateTime(), nullable=False),
    )

    op.create_table(
        "email_tokens",
        sa.Column("id", sa.Integer(), primary_key=True),
        user_fk("user_id", nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("email", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime()),
    )
    op.create_index("ix_email_tokens_user_id", "email_tokens", ["user_id"])

    op.create_table(
        "listings",
        sa.Column("id", sa.Integer(), primary_key=True),
        user_fk("owner_id", nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("price_cents", sa.Integer(), nullable=False),
        sa.Column("condition", sa.String(), nullable=False),
        sa.Column("area", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False, server_default="active"),
        sa.Column("hidden", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("embedding", Vector(768)),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("length(trim(title)) > 0 AND length(title) <= 100",
                           name="ck_listings_title"),
        sa.CheckConstraint("length(description) <= 2000", name="ck_listings_description"),
        sa.CheckConstraint("price_cents >= 0 AND price_cents <= 1000000",
                           name="ck_listings_price"),
        sa.CheckConstraint("condition IN ('new', 'like_new', 'good', 'fair')",
                           name="ck_listings_condition"),
        sa.CheckConstraint("area IN ('north_campus', 'south_campus', 'off_campus', 'other')",
                           name="ck_listings_area"),
        sa.CheckConstraint("status IN ('active', 'sold')", name="ck_listings_status"),
    )
    #inline, as for products: see 0001
    op.execute("ALTER TABLE listings ALTER COLUMN embedding SET STORAGE PLAIN")
    op.create_index("ix_listings_owner_id", "listings", ["owner_id"])
    op.create_index("ix_listings_created_at_id", "listings", ["created_at", "id"])

    op.create_table(
        "listing_images",
        sa.Column("id", sa.Integer(), primary_key=True),
        listing_fk(),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.CheckConstraint("position >= 0 AND position < 4",
                           name="ck_listing_images_position"),
        sa.UniqueConstraint("listing_id", "position", name="uq_listing_images_position"),
    )

    op.create_table(
        "jobs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(), nullable=False),
        listing_fk(),
        sa.Column("status", sa.String(), nullable=False, server_default="queued"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("run_after", sa.DateTime(), nullable=False),
        sa.Column("locked_at", sa.DateTime()),
        sa.Column("claim_token", sa.String(32)),
        sa.Column("last_error", sa.Text()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("status IN ('queued', 'running', 'done', 'failed')",
                           name="ck_jobs_status"),
    )
    op.create_index("ix_jobs_status_run_after", "jobs", ["status", "run_after"])

    op.create_table(
        "reports",
        sa.Column("id", sa.Integer(), primary_key=True),
        listing_fk(),
        user_fk("reporter_id", nullable=False),
        sa.Column("reason", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("length(reason) <= 500", name="ck_reports_reason"),
        sa.UniqueConstraint("listing_id", "reporter_id", name="uq_reports_once"),
    )


def downgrade():
    for table in ("reports", "jobs", "listing_images", "listings",
                  "email_tokens", "user_verifications"):
        op.drop_table(table)
