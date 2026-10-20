import base64
import pytest
from io import BytesIO
from PIL import Image
from sqlalchemy import select
from conftest import sign_in, headers
from app.models import tables as t
from app.pipelines.persistence import publish
from test_editing import seed


def test_private_image_attachment_and_cross_owner_access(api, monkeypatch):
    from app.api import images

    client, factory = api
    uploaded = []

    class TestStorage:
        def __init__(self, _):
            pass

        def upload(self, file, key, mime):
            uploaded.append((Image.open(file).format, mime))

        def sign_get(self, key):
            return "https://private.invalid/image"

    monkeypatch.setattr(images, "Storage", TestStorage)
    raw = BytesIO()
    Image.new("RGB", (30, 20), "blue").save(raw, "PNG")
    csrf = sign_in(client)
    response = client.post(
        "/api/v1/images", json={"data": base64.b64encode(raw.getvalue()).decode()}, headers=headers(csrf)
    )
    assert response.status_code == 201, response.text
    image_id = response.json()["id"]
    assert uploaded == [("WEBP", "image/webp")]
    project = client.post(
        "/api/v1/projects", json={"name": "真实图片契约", "cover_asset_id": image_id}, headers=headers(csrf)
    )
    assert project.status_code == 201, project.text
    assert client.get(f"/api/v1/images/{image_id}", follow_redirects=False).status_code == 307
    csrf = sign_in(client, "b")
    assert client.get(f"/api/v1/images/{image_id}", follow_redirects=False).status_code == 404
    assert (
        client.post(
            "/api/v1/projects",
            json={"name": "不能盗用封面", "cover_asset_id": image_id},
            headers=headers(csrf),
        ).status_code
        == 422
    )


def test_single_cleanup_keeps_other_drafts_roles_images_and_idempotency(api, monkeypatch):
    from app.pipelines import cleanup
    from app.workers.runtime import Lease

    client, factory = api
    episode_id, script = seed(factory)
    csrf = sign_in(client)
    with factory() as db:
        project = db.get(t.Project, db.get(t.Episode, episode_id).project_id)
        project_id = project.id
        other = t.Episode(project_id=project.id, episode_no=2)
        db.add(other)
        db.flush()
        copy = script.model_copy(deep=True)
        copy.episode_id = other.id
        publish(db, other, copy)
        db.add(
            t.MediaAsset(
                owner_id="user-a",
                episode_id=episode_id,
                kind="thumbnail_sprite",
                r2_key="test-only-frame",
                mime_type="image/jpeg",
                size_bytes=1,
                status="ready",
            )
        )
        db.add(
            t.MediaAsset(
                owner_id="user-a",
                project_id=project_id,
                kind="reference_image",
                r2_key="test-only-project-image",
                mime_type="image/webp",
                size_bytes=1,
                status="ready",
            )
        )
        db.add(
            t.Idempotency(
                owner_id="user-a",
                key="unrelated-request",
                request_hash="test",
                response={"unrelated": "keep me"},
                status_code=200,
            )
        )
        from datetime import timedelta

        db.add(
            t.UploadSession(
                owner_id="user-a",
                episode_id=episode_id,
                r2_key="unfinished-upload",
                filename="partial.mp4",
                expected_bytes=40,
                content_type="video/mp4",
                expires_at=t.now() + timedelta(hours=1),
                multipart_state={"provider_upload_id": "test-only-multipart"},
            )
        )
        db.commit()
        other_id = other.id
        export = t.Export(
            episode_id=other.id,
            project_id=project_id,
            format="docx",
            input_json={"episodes": [{"episode_id": episode_id}, {"episode_id": other.id}]},
        )
        db.add(export)
        db.flush()
        export_run = t.AnalysisRun(
            owner_id="user-a",
            episode_id=other.id,
            kind="export",
            state="exporting",
            lease_owner="test-only-active-export",
            config_json={"export_id": export.id},
        )
        db.add(export_run)
        db.commit()
        export_run_id = export_run.id
    deleted = client.delete(f"/api/v1/episodes/{episode_id}", headers=headers(csrf)).json()
    removed = []

    class TestStorage:
        def __init__(self, _):
            pass

        def delete(self, key):
            removed.append(key)

        def delete_prefix(self, key):
            removed.append(key)

        def abort_multipart(self, key, state):
            removed.append("abort:" + key)

    monkeypatch.setattr(cleanup, "Storage", TestStorage)
    lease = Lease(deleted["job_id"], factory)
    assert lease.acquire()
    from app.errors import AppError

    with pytest.raises(AppError, match="DELETION_WAITING_FOR_WORKER"):
        cleanup.clean_project(lease)
    assert not removed
    with factory() as db:
        active_export = db.get(t.AnalysisRun, export_run_id)
        assert active_export.cancel_requested_at
        active_export.lease_owner, active_export.state = None, "cancelled"
        db.commit()
    assert cleanup.clean_project(lease) == "ready"
    with factory() as db:
        assert db.get(t.Episode, other_id).current_script_id
        assert db.scalar(select(t.CurrentScript).where(t.CurrentScript.episode_id == episode_id)) is None
        assert len(db.scalars(select(t.Character)).all()) == len(script.characters)
        assert db.get(t.Idempotency, ("user-a", "unrelated-request")).response == {"unrelated": "keep me"}
    assert "test-only-frame" in removed and "test-only-project-image" not in removed
    assert "abort:unfinished-upload" in removed
    assert f"owners/user-a/exports/{export.id}.docx" in removed


def test_empty_project_still_cleans_manual_roles_and_project_images(api, monkeypatch):
    from app.pipelines import cleanup
    from app.workers.runtime import Lease

    client, factory = api
    csrf = sign_in(client)
    project = client.post("/api/v1/projects", json={"name": "空项目清理"}, headers=headers(csrf)).json()["id"]
    with factory() as db:
        db.add(t.Character(project_id=project, display_name="先建的角色", source_type="manual"))
        db.add(
            t.MediaAsset(
                owner_id="user-a",
                project_id=project,
                kind="reference_image",
                r2_key="empty-cover",
                mime_type="image/webp",
                size_bytes=1,
                status="ready",
            )
        )
        db.commit()
    response = client.delete(f"/api/v1/projects/{project}", headers=headers(csrf))
    assert response.status_code == 200
    with factory() as db:
        run = db.scalar(
            select(t.AnalysisRun)
            .join(t.Episode)
            .where(t.Episode.project_id == project, t.AnalysisRun.kind == "cleanup")
        )
        assert run
        run_id = run.id
    removed = []

    class TestStorage:
        def __init__(self, _):
            pass

        def delete(self, key):
            removed.append(key)

        def delete_prefix(self, key):
            removed.append(key)

    monkeypatch.setattr(cleanup, "Storage", TestStorage)
    lease = Lease(run_id, factory)
    assert lease.acquire()
    assert cleanup.clean_project(lease) == "ready"
    with factory() as db:
        assert not db.scalar(select(t.Character).where(t.Character.project_id == project))
        assert db.get(t.Project, project).name == "已删除项目"
    assert "empty-cover" in removed
