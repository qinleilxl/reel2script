import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  BookOpen,
  Clapperboard,
  FolderClosed,
  Upload,
} from "lucide-react";
export function ProjectGlyph({ name }: { name: string }) {
  return (
    <span className="project-glyph" aria-hidden="true">
      <span>{name.trim().slice(0, 1) || "剧"}</span>
    </span>
  );
}
export function ErrorBanner({
  error,
  retry,
}: {
  error: Error | null | undefined;
  retry: () => void;
}) {
  return error ? (
    <div className="page-error" role="alert">
      <span>{error.message}</span>
      <button onClick={retry}>重新加载</button>
    </div>
  ) : null;
}
export function PageHeading({
  eyebrow,
  title,
  description,
  children,
}: {
  eyebrow: string;
  title: string;
  description?: string;
  children?: ReactNode;
}) {
  return (
    <div className="page-heading">
      <div>
        <span className="eyebrow">{eyebrow}</span>
        <h1>{title}</h1>
        {description && <p>{description}</p>}
      </div>
      {children && <div className="page-heading-actions">{children}</div>}
    </div>
  );
}
export function GuidePage() {
  return (
    <main className="product-page guide-page">
      <div className="product-heading">
        <div>
          <h1>使用指南</h1>
          <p>导入、生成、校对、导出，围绕每一集的当前稿完成整理。</p>
        </div>
      </div>
      <div className="guide-steps">
        {[
          {
            icon: FolderClosed,
            title: "建立短剧项目",
            text: "填写作品名称即可创建项目。简介、题材、预计集数和封面可以之后完善。",
          },
          {
            icon: Upload,
            title: "上传后确认生成",
            text: "单集和多集使用同一素材列表。上传后调整顺序与标题，再明确点击确认生成；上传和排序不会自动调用模型。",
          },
          {
            icon: Clapperboard,
            title: "对照原片校对",
            text: "在三栏工作台点击条目定位原片，修改文字、角色与时间。有效输入停顿约一秒后自动保存。",
          },
        ].map(({ icon: Icon, title, text }, i) => (
          <section key={title}>
            <span className="guide-step-number">0{i + 1}</span>
            <Icon size={23} />
            <h2>{title}</h2>
            <p>{text}</p>
          </section>
        ))}
      </div>
      <section className="product-card guide-reference">
        <h2>工作台与当前稿</h2>
        <dl>
          {[
            [
              "角色库",
              "角色名称由项目统一管理，改名和合并会同步到各集当前稿与之后的导出。",
            ],
            [
              "时间与定位",
              "每集使用独立的视频播放时钟，允许合理重叠。采样或模型估计的时间可手工调整。",
            ],
            [
              "保存与撤销",
              "保存直接修改当前稿；本次编辑会话可以撤销和重做。两个窗口同时修改会提示冲突。",
            ],
            [
              "字幕用字对照",
              "遇到字幕与正文用字不一致，可筛选“字幕用字差异”，回看原片后只替换差异文字。完整段落、标点、角色和时间保持原样；识读结果不一致时仍需手动核对。",
            ],
            [
              "重新生成",
              "生成成功后直接替换所选范围，包含手工修改。生成失败时，现有当前稿仍可使用。",
            ],
            [
              "校对完成",
              "确认本条与标记本集完成是独立操作。修改已完成稿后，需要重新标记完成。",
            ],
            [
              "导出",
              "在导出中心选择整部、选集或连续区间。未生成的剧集可以明确排除；文件使用提交时的当前内容。",
            ],
            [
              "结果核对",
              "解析完成不代表台词与人物已全部核准。当前独立 ASR、自动复核及第二视觉暂停，未知角色与估计时间请对照原片核对。",
            ],
          ].map(([title, text]) => (
            <div key={title}>
              <dt>{title}</dt>
              <dd>{text}</dd>
            </div>
          ))}
        </dl>
      </section>
      <Link className="text-link" to="/projects">
        <BookOpen size={16} />
        返回我的短剧
        <ArrowRight size={14} />
      </Link>
    </main>
  );
}
