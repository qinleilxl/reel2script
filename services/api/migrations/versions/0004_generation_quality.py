"""Freeze per-batch quality and distinguish prior non-thinking throughput evidence."""

from alembic import op
import sqlalchemy as sa

revision = "0004_generation_quality"
down_revision = "0003_series_batches"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "series_batches", sa.Column("quality", sa.String(20), nullable=False, server_default="fast")
    )
    with op.batch_alter_table("series_batches") as batch:
        batch.alter_column("quality", existing_type=sa.String(20), server_default=None)


def downgrade():
    op.drop_column("series_batches", "quality")
