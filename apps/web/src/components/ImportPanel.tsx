import { useRef, useState, type FormEvent } from "react";
import { Link2, LoaderCircle } from "lucide-react";
import { api } from "../lib/api/client";
import { Button } from "./ui/button";
import type { ImportManifest } from "../lib/import-workspace";
type Preview = {
  status: string;
  title: string | null;
  provider: string;
  reason_code: string | null;
  episodes: {
    title: string | null;
    episode_number: number | null;
    importable: boolean;
    source_ref: string | null;
  }[];
};
export function LinkImportPanel({
  projectId,
  token,
  onImported,
}: {
  projectId: string;
  token: string;
  onImported: (manifest: ImportManifest) => void;
}) {
  const [url, setUrl] = useState(""),
    [preview, setPreview] = useState<Preview | null>(null),
    [selected, setSelected] = useState(0),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const intent = useRef<{
    key: string;
    body: { source_ref: string; title: string; expected_token: string };
  } | null>(null);
  async function resolve(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setPreview(null);
    try {
      setPreview(
        await api<Preview>("/imports/resolve", {
          method: "POST",
          body: { url },
        }),
      );
      setSelected(0);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="product-card link-import-card">
      <h2>从视频链接导入</h2>
      <p className="muted">
        先检查来源能否获取，再导入视频。此步骤不会生成剧本。
      </p>
      <form onSubmit={resolve}>
        <label>
          视频链接
          <input
            type="url"
            required
            aria-label="视频链接"
            value={url}
            placeholder="粘贴视频页面或媒体直链"
            disabled={busy || !!intent.current}
            onChange={(e) => {
              setUrl(e.target.value);
              setPreview(null);
            }}
          />
        </label>
        <Button
          type="submit"
          variant="outline"
          disabled={busy || !!intent.current}
        >
          <Link2 size={14} />
          检查来源
        </Button>
      </form>
      {preview && (
        <div className="link-preview">
          <strong>{preview.title || "来源信息"}</strong>
          <p>
            {preview.episodes.some((e) => e.importable)
              ? "已找到可导入的视频来源。"
              : "此来源暂不能直接获取视频，可改为上传本地文件。"}
          </p>
          {preview.episodes.length > 1 && (
            <label>
              选择视频
              <select
                value={selected}
                onChange={(e) => setSelected(Number(e.target.value))}
                disabled={busy || !!intent.current}
              >
                {preview.episodes.map((e, i) => (
                  <option value={i} key={i}>
                    {e.title || `视频 ${i + 1}`}
                    {e.importable ? "" : "（不可导入）"}
                  </option>
                ))}
              </select>
            </label>
          )}
          {preview.episodes[selected]?.importable && (
            <Button
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                setError("");
                try {
                  const source = preview.episodes[selected];
                  const request = intent.current ?? {
                    key: crypto.randomUUID(),
                    body: {
                      source_ref: source.source_ref!,
                      title: source.title ?? preview.title ?? "",
                      expected_token: token,
                    },
                  };
                  intent.current = request;
                  const result = await api<{ manifest: ImportManifest }>(
                    `/projects/${projectId}/link-imports`,
                    { method: "POST", key: request.key, body: request.body },
                  );
                  intent.current = null;
                  setPreview(null);
                  setUrl("");
                  onImported(result.manifest);
                } catch (e) {
                  setError((e as Error).message);
                } finally {
                  setBusy(false);
                }
              }}
            >
              {busy ? <LoaderCircle className="spinning" size={14} /> : null}
              导入视频
            </Button>
          )}
        </div>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
