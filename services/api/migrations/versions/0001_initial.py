"""Initial v2.1 schema. Frozen metadata avoids migrations changing with future ORM edits."""

from alembic import op
from app.models.initial_schema import metadata

revision = "0001"
down_revision = None


def upgrade():
    metadata.create_all(op.get_bind())


def downgrade():
    metadata.drop_all(op.get_bind())
