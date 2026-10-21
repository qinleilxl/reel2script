"""Bounded replay retention and atomic model budget accounting."""

from alembic import op
import sqlalchemy as sa

revision = "0007_runtime_optimization"
down_revision = "0006_current_draft"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("idempotency_keys", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_idempotency_keys_expires_at", "idempotency_keys", ["expires_at"])
    op.create_table(
        "model_budget_reservations",
        sa.Column("lease_owner", sa.String(100), nullable=True),
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("analysis_runs.id"), nullable=False),
        sa.Column("stage_key", sa.String(100), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("reserved_cny", sa.Numeric(18, 6)),
        sa.Column("settled_cny", sa.Numeric(18, 6)),
        sa.Column("resolution_note", sa.Text()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_budget_owner_state", "model_budget_reservations", ["owner_id", "state"])
    for column in ["project_id", "run_id"]:
        op.create_index("ix_model_budget_reservations_" + column, "model_budget_reservations", [column])
    with op.batch_alter_table("model_usages") as batch:
        batch.add_column(sa.Column("budget_reservation_id", sa.String(36), nullable=True))
        batch.create_foreign_key(
            "fk_usage_budget_reservation", "model_budget_reservations", ["budget_reservation_id"], ["id"]
        )
    op.create_index("ix_session_expiry", "sessions", ["expires_at"])
    op.create_index("ix_login_identity_time", "login_attempts", ["identity_hash", "created_at"])
    op.create_index("ix_project_owner_updated", "projects", ["owner_id", "deleted_at", "updated_at"])
    op.create_index("ix_run_episode_created", "analysis_runs", ["episode_id", "created_at", "id"])


def downgrade():
    for name, table in [
        ("ix_run_episode_created", "analysis_runs"),
        ("ix_project_owner_updated", "projects"),
        ("ix_login_identity_time", "login_attempts"),
        ("ix_session_expiry", "sessions"),
    ]:
        op.drop_index(name, table_name=table)
    with op.batch_alter_table("model_usages") as batch:
        batch.drop_constraint("fk_usage_budget_reservation", type_="foreignkey")
        batch.drop_column("budget_reservation_id")
    op.drop_table("model_budget_reservations")
    op.drop_index("ix_idempotency_keys_expires_at", table_name="idempotency_keys")
    op.drop_column("idempotency_keys", "expires_at")
