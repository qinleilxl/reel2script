"""Durable whole-series queue; task IDs and immutable result versions survive reloads."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_series_batches"
down_revision = "0002_generation_previews"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "series_batches",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("state", sa.String(30), nullable=False),
        sa.Column("items", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=False),
        sa.Column("max_model_cost_cny", sa.Float(), nullable=False),
    )
    op.create_index("ix_series_batches_project_id", "series_batches", ["project_id"])
    op.create_index("ix_series_batches_owner_id", "series_batches", ["owner_id"])


def downgrade():
    op.drop_table("series_batches")
