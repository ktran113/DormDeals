"""users and products, with pgvector

Revision ID: 0001
Revises:
"""
from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(), nullable=False),
        sa.Column("password", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime()),
    )
    op.create_index("ix_users_id", "users", ["id"])
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "products",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("asin", sa.String()),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("category", sa.String()),
        sa.Column("price", sa.Float()),
        sa.Column("image_url", sa.String()),
        sa.Column("local_image_path", sa.String()),
        sa.Column("alt_image_urls", sa.Text()),
        sa.Column("embedding", sa.LargeBinary()),
        #no index: exact search, see search.py
        sa.Column("embedding_siglip", Vector(768)),
        sa.Column("created_at", sa.DateTime()),
    )
    #a vector is about 3 KB, so by default Postgres moves it out of the table
    #(TOAST) and every exact scan has to fetch it back, row by row. Inline
    #storage made the scan several times faster: results/pgvector_vs_faiss.md
    op.execute("ALTER TABLE products ALTER COLUMN embedding_siglip SET STORAGE PLAIN")
    op.create_index("ix_products_id", "products", ["id"])
    op.create_index("ix_products_asin", "products", ["asin"], unique=True)
    op.create_index("ix_products_category", "products", ["category"])


def downgrade():
    op.drop_table("products")
    op.drop_table("users")
