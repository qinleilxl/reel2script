import { useState } from "react";

import { Link } from "react-router-dom";

import { ArrowRight, BookOpen } from "lucide-react";

import { Button } from "../../components/ui/button";

import { readPreferences, type Preferences } from "../../lib/product";

export function AccountSettings({
  user,
}: {
  user: { id: string; email: string };
}) {
  const [prefs, setPrefs] = useState(() => readPreferences(user.id)),
    [saved, setSaved] = useState(false),
    [error, setError] = useState("");
  return (
    <main className="product-page form-page">
      <div className="product-heading">
        <div>
          <h1>设置</h1>
          <p>账号信息与本机工作偏好。</p>
        </div>
      </div>
      <section className="product-card project-form">
        <h2>账号</h2>
        <label>
          登录邮箱
          <input value={user.email} readOnly />
        </label>
        <p className="muted">素材、剧本与项目按当前账号保存。</p>
      </section>
      <form
        className="product-card project-form"
        onSubmit={(e) => {
          e.preventDefault();
          try {
            localStorage.setItem(
              `preferences:${user.id}`,
              JSON.stringify(prefs),
            );
            setSaved(true);
            setError("");
          } catch {
            setError("本机无法保存偏好，请检查浏览器存储空间。");
          }
        }}
      >
        <h2>工作偏好</h2>
        <label>
          默认导出格式
          <select
            value={prefs.exportFormat}
            onChange={(e) => {
              setPrefs({
                ...prefs,
                exportFormat: e.target.value as Preferences["exportFormat"],
              });
              setSaved(false);
            }}
          >
            <option value="docx">Word 剧本</option>
            <option value="json">JSON</option>
            <option value="txt">纯文本</option>
            <option value="srt">字幕 ZIP</option>
          </select>
        </label>
        <label className="check-row">
          <input
            type="checkbox"
            checked={prefs.follow}
            onChange={(e) => {
              setPrefs({ ...prefs, follow: e.target.checked });
              setSaved(false);
            }}
          />
          播放时自动跟随当前条目
        </label>
        <p className="muted">偏好保存在此浏览器，按当前账号区分。</p>
        <Button type="submit">保存偏好</Button>
        {saved && <p role="status">已保存</p>}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
      </form>
      <section className="product-card project-form">
        <h2>帮助</h2>
        <Link className="text-link" to="/guide">
          <BookOpen size={16} />
          查看使用指南
          <ArrowRight size={14} />
        </Link>
      </section>
    </main>
  );
}
