from app.models.tables import AnalysisRun
from app.pipelines.media import prepare_media


def run_pipeline(lease):
    with lease.factory() as db:
        run = db.get(AnalysisRun, lease.run_id)
        kind = run.kind
        if kind in {"analyze", "range"} and run.config_json.get("candidate_only"):
            from app.errors import AppError

            raise AppError("OBSOLETE_GENERATION_REQUEST", "旧候选任务已停用，请重新提交当前稿生成意图", 409)
    if kind == "prepare":
        prepare_media(lease)
        state = "ready"
    elif kind == "import":
        from app.pipelines.operations import import_media

        state = import_media(lease)
    elif kind == "export":
        from app.pipelines.operations import export_version

        state = export_version(lease)
    elif kind == "cleanup":
        from app.pipelines.cleanup import clean_project

        state = clean_project(lease)
    elif kind == "thumbnails":
        from app.pipelines.thumbnails import generate_thumbnails

        state = generate_thumbnails(lease)
    else:
        from app.pipelines.analysis import analyze

        state = analyze(lease)
    lease.check()
    with lease.factory() as db:
        run = db.get(AnalysisRun, lease.run_id)
        run.state, run.error_json = state, None
        db.commit()
