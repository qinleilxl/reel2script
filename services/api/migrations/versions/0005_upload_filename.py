"""Keep actual source filenames independently of editable episode titles."""

from alembic import op
import sqlalchemy as sa

revision = "0005_upload_filename"
down_revision = "0004_generation_quality"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("upload_sessions", sa.Column("filename", sa.String(255), nullable=False, server_default=""))


def downgrade():
    op.drop_column("upload_sessions", "filename")
