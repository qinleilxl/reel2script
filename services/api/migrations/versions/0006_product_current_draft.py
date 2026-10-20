"""Project metadata and one mutable current draft, materialized from the selected legacy snapshot."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0006_current_draft"
down_revision = "0005_upload_filename"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("projects") as batch:
        batch.alter_column("authorized_use_scope", existing_type=sa.Text(), nullable=True)
        batch.add_column(sa.Column("description", sa.Text(), nullable=False, server_default=""))
        batch.add_column(sa.Column("genre", sa.String(100), nullable=False, server_default=""))
        batch.add_column(sa.Column("expected_episodes", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("cover_asset_id", sa.String(36), nullable=True))
        batch.add_column(
            sa.Column("default_quality", sa.String(20), nullable=False, server_default="balanced")
        )
        batch.add_column(sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
    episode_args = (
        {"table_args": [sa.CheckConstraint("episode_no >= 1", name="ck_episodes_number")]}
        if op.get_bind().dialect.name == "sqlite"
        else {}
    )
    with op.batch_alter_table("episodes", **episode_args) as batch:
        batch.add_column(sa.Column("current_script_id", sa.String(36), nullable=True))
        batch.add_column(sa.Column("review_completed_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    with op.batch_alter_table("characters") as batch:
        batch.alter_column("source_run_id", existing_type=sa.String(36), nullable=True)
        batch.add_column(sa.Column("source_type", sa.String(20), nullable=False, server_default="model"))
        batch.add_column(sa.Column("role_type", sa.String(30), nullable=False, server_default="unspecified"))
        batch.add_column(sa.Column("avatar_asset_id", sa.String(36), nullable=True))
        batch.add_column(sa.Column("merged_into_id", sa.String(36), nullable=True))
        batch.create_foreign_key("fk_characters_merge_target", "characters", ["merged_into_id"], ["id"])
        batch.add_column(sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("revision", sa.Integer(), nullable=False, server_default="1"))
        batch.add_column(sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    with op.batch_alter_table("url_import_jobs") as batch:
        batch.alter_column("permission_attestation", existing_type=sa.JSON(), nullable=True)
    with op.batch_alter_table("media_assets") as batch:
        batch.alter_column("episode_id", existing_type=sa.String(36), nullable=True)
        batch.add_column(sa.Column("project_id", sa.String(36), nullable=True))
        batch.create_foreign_key("fk_media_project", "projects", ["project_id"], ["id"])
        batch.create_index("ix_media_assets_project_id", ["project_id"])
    with op.batch_alter_table("exports") as batch:
        batch.alter_column("script_version_id", existing_type=sa.String(36), nullable=True)
        batch.add_column(sa.Column("project_id", sa.String(36), nullable=True))
        batch.create_foreign_key("fk_exports_project", "projects", ["project_id"], ["id"])
        batch.add_column(sa.Column("input_json", sa.JSON().with_variant(JSONB, "postgresql"), nullable=True))
    op.create_table(
        "current_scripts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("episode_id", sa.String(36), sa.ForeignKey("episodes.id"), nullable=False),
        sa.Column("source_run_id", sa.String(36), sa.ForeignKey("analysis_runs.id"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("dialogue_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("pending_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("confirmed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("character_counts", sa.JSON().with_variant(JSONB, "postgresql"), nullable=False),
        sa.Column("snapshot", sa.JSON().with_variant(JSONB, "postgresql"), nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_current_scripts_episode_id", "current_scripts", ["episode_id"], unique=True)
    bind = op.get_bind()
    metadata = sa.MetaData()
    episodes = sa.Table("episodes", metadata, autoload_with=bind)
    versions = sa.Table("script_versions", metadata, autoload_with=bind)
    current = sa.Table("current_scripts", metadata, autoload_with=bind)
    projects = sa.Table("projects", metadata, autoload_with=bind)
    # Copy only the actually selected draft. Candidate/history snapshots are never activated.
    selected = (
        bind.execute(
            sa.select(
                episodes.c.id.label("selected_episode_id"),
                versions.c.id.label("draft_id"),
                versions.c.source_run_id,
                versions.c.snapshot,
                versions.c.created_by,
                versions.c.created_at,
            ).join(
                versions,
                (episodes.c.current_version_id == versions.c.id) & (versions.c.episode_id == episodes.c.id),
            )
        )
        .mappings()
        .all()
    )
    for item in selected:
        stamp = item["created_at"]
        snapshot = item["snapshot"]
        dialogue = [s for s in snapshot.get("segments", []) if s.get("type") == "dialogue"]
        unknown = {
            c["id"]
            for c in snapshot.get("characters", [])
            if "未知" in c.get("name", "") or "待确认" in c.get("name", "")
        }
        issues = {
            sid
            for issue in snapshot.get("review_issues", [])
            if issue.get("status") != "resolved"
            for sid in issue.get("segment_ids", [])
        }
        counts = {c["id"]: 0 for c in snapshot.get("characters", [])}
        for segment in dialogue:
            if segment.get("character_id"):
                key = segment["character_id"]
                counts[key] = counts.get(key, 0) + 1
        bind.execute(
            current.insert().values(
                id=item["draft_id"],
                episode_id=item["selected_episode_id"],
                source_run_id=item["source_run_id"],
                snapshot=snapshot,
                revision=1,
                updated_by=item["created_by"],
                dialogue_count=len(dialogue),
                character_counts=counts,
                pending_count=sum(
                    s.get("verification", {}).get("status") != "human_verified"
                    and (
                        not s.get("character_id")
                        or s.get("character_id") in unknown
                        or s["id"] in issues
                        or s.get("verification", {}).get("requires_human_review", False)
                    )
                    for s in dialogue
                ),
                confirmed_count=sum(
                    s.get("verification", {}).get("status") == "human_verified" for s in dialogue
                ),
                created_at=stamp,
                updated_at=stamp,
            )
        )
        bind.execute(
            episodes.update()
            .where(episodes.c.id == item["selected_episode_id"])
            .values(
                current_script_id=item["draft_id"],
                updated_at=stamp,
            )
        )
    # Unknown historical edit times remain NULL; never label migration time as user activity.
    for project_id, stamp in bind.execute(
        sa.select(episodes.c.project_id, sa.func.max(current.c.updated_at))
        .join(current, current.c.episode_id == episodes.c.id)
        .group_by(episodes.c.project_id)
    ):
        bind.execute(projects.update().where(projects.c.id == project_id).values(updated_at=stamp))


def downgrade():
    op.drop_index("ix_current_scripts_episode_id", table_name="current_scripts")
    op.drop_table("current_scripts")
    with op.batch_alter_table("media_assets") as batch:
        batch.drop_constraint("fk_media_project", type_="foreignkey")
        batch.drop_index("ix_media_assets_project_id")
        batch.drop_column("project_id")
    with op.batch_alter_table("exports") as batch:
        batch.drop_constraint("fk_exports_project", type_="foreignkey")
        batch.drop_column("input_json")
        batch.drop_column("project_id")
    with op.batch_alter_table("characters") as batch:
        batch.drop_constraint("fk_characters_merge_target", type_="foreignkey")
        for name in [
            "deleted_at",
            "revision",
            "updated_at",
            "merged_into_id",
            "avatar_asset_id",
            "role_type",
            "source_type",
        ]:
            batch.drop_column(name)
        # New manually-created characters have no run. Keep nullable for a lossless downgrade.
    with op.batch_alter_table("episodes") as batch:
        for name in ["deleted_at", "updated_at", "review_completed_at", "current_script_id"]:
            batch.drop_column(name)
    with op.batch_alter_table("projects") as batch:
        for name in [
            "updated_at",
            "default_quality",
            "cover_asset_id",
            "expected_episodes",
            "genre",
            "description",
        ]:
            batch.drop_column(name)
    # Deprecated attestation/scope stay nullable: downgrade must not fabricate declarations.
