import { useState, type FormEvent } from "react";

import { Link, useNavigate, useOutletContext } from "react-router-dom";

import { useQueryClient } from "@tanstack/react-query";

import { ArrowLeft, ArrowRight, Trash2 } from "lucide-react";

import { api } from "../../lib/api/client";

import { Button } from "../../components/ui/button";

import { Dialog } from "../../components/ui/dialog";

import { ImagePicker } from "../../components/ImagePicker";

import { type Project } from "../../lib/library";

import { type Overview } from "../../lib/product";

export function ProjectForm({ project }: { project?: Project }) {
  const client = useQueryClient(),
    navigate = useNavigate();
  const [busy, setBusy] = useState(false),
    [imageBusy, setImageBusy] = useState(false),
    [imageId, setImageId] = useState(project?.cover_asset_id ?? null),
    [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const action = (event.nativeEvent as SubmitEvent).submitter?.getAttribute(
      "value",
    );
    const values = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      const result = await api<Project>(
        project ? `/projects/${project.id}` : "/projects",
        {
          method: project ? "PATCH" : "POST",
          body: {
            name: String(values.get("name")).trim(),
            description: String(values.get("description")).trim(),
            genre: String(values.get("genre")).trim(),
            expected_episodes: values.get("expected")
              ? Number(values.get("expected"))
              : null,
            source_language: values.get("language") || "zh",
            default_quality: values.get("quality") || "balanced",
            cover_asset_id: imageId,
          },
        },
      );
      await Promise.all([
        client.invalidateQueries({ queryKey: ["projects"] }),
        client.invalidateQueries({ queryKey: ["project-summaries"] }),
        client.invalidateQueries({ queryKey: ["overview", result.id] }),
        client.invalidateQueries({ queryKey: ["project", result.id] }),
      ]);
      navigate(`/projects/${result.id}${action === "import" ? "/import" : ""}`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="product-card project-form" onSubmit={submit}>
      <div className="card-heading">
        <h2>{project ? "基本信息" : "项目资料"}</h2>
        <span className="muted">仅项目名称必填</span>
      </div>
      <ImagePicker
        label="项目封面"
        value={imageId}
        onChange={setImageId}
        onBusy={setImageBusy}
        projectId={project?.id}
      />
      <label>
        项目名称
        <input
          autoFocus
          name="name"
          required
          maxLength={200}
          defaultValue={project?.name}
          placeholder="输入短剧名称"
          disabled={busy}
        />
      </label>
      <label>
        项目简介
        <textarea
          name="description"
          rows={4}
          maxLength={5000}
          defaultValue={project?.description}
          placeholder="简要介绍这部作品（选填）"
          disabled={busy}
        />
      </label>
      <div className="form-grid">
        <label>
          题材
          <input
            name="genre"
            maxLength={100}
            defaultValue={project?.genre}
            placeholder="例如：古装、都市（选填）"
            disabled={busy}
          />
        </label>
        <label>
          预计集数
          <input
            name="expected"
            type="number"
            min={1}
            max={10000}
            defaultValue={project?.expected_episodes ?? ""}
            placeholder="选填，不作为上传上限"
            disabled={busy}
          />
        </label>
        <label>
          素材语言
          <select
            name="language"
            defaultValue={project?.source_language ?? "zh"}
            disabled={busy}
          >
            <option value="zh">中文</option>
            <option value="auto">自动识别</option>
            <option value="en">英语</option>
          </select>
        </label>
        <label>
          默认生成方式
          <select
            name="quality"
            defaultValue={project?.default_quality ?? "balanced"}
            disabled={busy}
          >
            <option value="balanced">标准</option>
            <option value="fast">快速</option>
            <option value="accurate">精细</option>
          </select>
          <small>仅用于之后提交的新任务</small>
        </label>
      </div>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <div className="form-actions">
        <Button
          disabled={busy || imageBusy}
          type="submit"
          value={project ? "save" : "import"}
        >
          {busy ? "保存中…" : project ? "保存项目信息" : "创建并添加剧集"}
          <ArrowRight size={15} />
        </Button>
        {!project && (
          <Button
            disabled={busy || imageBusy}
            variant="outline"
            type="submit"
            value="create"
          >
            仅创建项目
          </Button>
        )}
      </div>
    </form>
  );
}

export function NewProject() {
  return (
    <main className="product-page form-page">
      <Link className="back-link" to="/projects">
        <ArrowLeft size={15} />
        我的短剧
      </Link>
      <div className="product-heading">
        <div>
          <h1>新建项目</h1>
          <p>一部作品，一个项目。角色与剧集在这里集中管理。</p>
        </div>
      </div>
      <ProjectForm />
    </main>
  );
}

export function ProjectSettings() {
  const { project } = useOutletContext<Overview>();
  const [deleting, setDeleting] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const client = useQueryClient(),
    navigate = useNavigate();
  return (
    <>
      <ProjectForm key={project.id} project={project} />
      <section className="product-card danger-zone">
        <div>
          <h2>删除项目</h2>
          <p>将停止相关任务，清理本项目视频、剧本、角色和导出文件。</p>
        </div>
        <Button variant="outline" onClick={() => setDeleting(true)}>
          <Trash2 size={15} />
          删除项目
        </Button>
      </section>
      {deleting && (
        <Dialog
          title={`删除“${project.name}”？`}
          description={`包括 ${project.episode_count} 集视频、当前稿、项目角色及导出文件。此操作会清理私有存储，无法在产品中恢复。`}
          onClose={() => setDeleting(false)}
          busy={busy}
        >
          {error && <p className="error">{error}</p>}
          <div className="dialog-actions">
            <Button
              variant="outline"
              onClick={() => setDeleting(false)}
              disabled={busy}
            >
              取消
            </Button>
            <Button
              className="button-danger"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                try {
                  await api(`/projects/${project.id}`, { method: "DELETE" });
                  await client.invalidateQueries({ queryKey: ["projects"] });
                  await client.invalidateQueries({
                    queryKey: ["project-summaries"],
                  });
                  navigate("/projects");
                } catch (e) {
                  setError((e as Error).message);
                } finally {
                  setBusy(false);
                }
              }}
            >
              确认删除项目
            </Button>
          </div>
        </Dialog>
      )}
    </>
  );
}
