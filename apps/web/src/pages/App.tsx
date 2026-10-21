import { lazy, Suspense, useEffect, useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Link,
  NavLink,
  Navigate,
  Route,
  Routes,
  useLocation,
  useParams,
} from "react-router-dom";
import {
  ArrowRight,
  ChevronDown,
  Clapperboard,
  Film,
  FolderClosed,
  Layers3,
  BookOpen,
  Plus,
  LogOut,
  Menu,
  X,
  Eye,
  EyeOff,
  LoaderCircle,
  Settings,
  CirclePlay,
} from "lucide-react";
import { api, ApiError, setCsrf } from "../lib/api/client";
import { Button } from "../components/ui/button";
import { RouteBoundary } from "../components/ui/route-boundary";
const MyProjects = lazy(() =>
  import("./product/library").then((module) => ({
    default: module.MyProjects,
  })),
);
const NewProject = lazy(() =>
  import("./product/project-form").then((module) => ({
    default: module.NewProject,
  })),
);
const ProjectLayout = lazy(() =>
  import("./product/layout").then((module) => ({
    default: module.ProjectLayout,
  })),
);
const ProjectOverview = lazy(() =>
  import("./product/overview").then((module) => ({
    default: module.ProjectOverview,
  })),
);
const ProjectEpisodes = lazy(() =>
  import("./product/episodes").then((module) => ({
    default: module.ProjectEpisodes,
  })),
);
const ProjectSettings = lazy(() =>
  import("./product/project-form").then((module) => ({
    default: module.ProjectSettings,
  })),
);
const ProjectCharacters = lazy(() =>
  import("./product/characters").then((module) => ({
    default: module.ProjectCharacters,
  })),
);
const ProjectExport = lazy(() =>
  import("./product/export").then((module) => ({
    default: module.ProjectExport,
  })),
);
const AccountSettings = lazy(() =>
  import("./product/account").then((module) => ({
    default: module.AccountSettings,
  })),
);
const ProjectActivity = lazy(() =>
  import("./product/activity").then((module) => ({
    default: module.ProjectActivity,
  })),
);
const GuidePage = lazy(() =>
  import("./Library").then((module) => ({ default: module.GuidePage })),
);
const SeriesPage = lazy(() =>
  import("./Series").then((module) => ({ default: module.SeriesPage })),
);
const BatchImportPage = lazy(() =>
  import("./BatchImport").then((module) => ({
    default: module.BatchImportPage,
  })),
);
type User = { id: string; email: string; csrf_token: string };
const Studio = lazy(() =>
  import("./Studio").then((module) => ({ default: module.Studio })),
);
function StudioPage() {
  return (
    <Suspense
      fallback={
        <div className="empty-state" role="status">
          正在打开校对工作台…
        </div>
      }
    >
      <Studio />
    </Suspense>
  );
}
export function App() {
  const client = useQueryClient();
  const me = useQuery({
    queryKey: ["me"],
    queryFn: async () => {
      const data = await api<User>("/auth/me");
      setCsrf(data.csrf_token);
      return data;
    },
  });
  if (me.isPending)
    return (
      <div className="app-boot" role="status">
        <Logo />
        <LoaderCircle className="spinning" size={20} />
        <span>正在打开工作室…</span>
      </div>
    );
  if (!me.data) {
    if (me.error && !(me.error instanceof ApiError && me.error.status === 401))
      return (
        <div className="app-boot">
          <Logo />
          <p role="alert">暂时无法连接工作室，请检查本地服务或网络。</p>
          <Button onClick={() => void me.refetch()}>重新连接</Button>
        </div>
      );
    return (
      <Login
        onLogin={() => void client.invalidateQueries({ queryKey: ["me"] })}
      />
    );
  }
  return <AppShell user={me.data} />;
}
export function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <span className={`brand ${compact ? "brand-compact" : ""}`}>
      <span className="brand-symbol">
        <CirclePlay size={22} />
      </span>
      {!compact && (
        <span className="brand-wordmark">
          Reel<span>2</span>Script
        </span>
      )}
    </span>
  );
}
function LegacyStudio() {
  const { projectId, episodeId } = useParams();
  const location = useLocation();
  return (
    <Navigate
      replace
      to={`/projects/${projectId}/episodes/${episodeId}/editor${location.search}${location.hash}`}
    />
  );
}
function AppShell({ user }: { user: User }) {
  const location = useLocation(),
    client = useQueryClient();
  const [menu, setMenu] = useState(false),
    [account, setAccount] = useState(false),
    [error, setError] = useState("");
  const studio =
    location.pathname.endsWith("/editor") ||
    location.pathname.endsWith("/processing");
  useEffect(() => {
    setMenu(false);
    setAccount(false);
    window.scrollTo({ top: 0 });
    document.title = `${studio ? "校对工作台" : "短剧工作室"} · Reel2Script`;
  }, [location.pathname, studio]);
  useEffect(() => {
    const close = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setMenu(false);
        setAccount(false);
      }
    };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, []);
  useEffect(() => {
    if (!menu) return;
    const panel = document.querySelector<HTMLElement>(".product-sidebar");
    panel?.querySelector<HTMLElement>("button,a")?.focus();
    const trap = (e: KeyboardEvent) => {
      if (e.key !== "Tab" || !panel) return;
      const items = Array.from(
          panel.querySelectorAll<HTMLElement>("a,button"),
        ).filter((el) => getComputedStyle(el).display !== "none"),
        first = items[0],
        last = items.at(-1);
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last?.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first?.focus();
      }
    };
    document.addEventListener("keydown", trap);
    return () => {
      document.removeEventListener("keydown", trap);
      document.querySelector<HTMLButtonElement>(".mobile-nav-toggle")?.focus();
    };
  }, [menu]);
  return (
    <div
      className={`product-shell ${studio ? "product-shell-studio" : ""} ${menu ? "nav-open" : ""}`}
    >
      <a className="skip-link" href="#app-content">
        跳到主要内容
      </a>
      <header className="product-topbar">
        <Link to="/projects" aria-label="Reel2Script 我的短剧">
          <Logo />
        </Link>
        <div className="product-topbar-center">短剧 · 视频转剧本工作室</div>
        <div className="header-right">
          <Link className="header-help" to="/guide" aria-label="使用指南">
            <BookOpen size={18} />
          </Link>
          <div className="account-wrap">
            <button
              className="account-trigger"
              aria-label="账户菜单"
              aria-expanded={account}
              onClick={() => setAccount(!account)}
            >
              <span className="account-avatar">
                {user.email[0].toUpperCase()}
              </span>
              <span className="account-name">{user.email.split("@")[0]}</span>
              <ChevronDown size={13} />
            </button>
            {account && (
              <>
                <button
                  className="account-dismiss"
                  aria-label="关闭账户菜单"
                  tabIndex={-1}
                  onClick={() => setAccount(false)}
                />
                <div className="account-menu">
                  <span>当前账户</span>
                  <strong>{user.email}</strong>
                  <Link className="text-link" to="/settings">
                    <Settings size={15} />
                    账号设置
                  </Link>
                  <Button
                    variant="ghost"
                    onClick={async () => {
                      try {
                        await api("/auth/logout", { method: "POST", body: {} });
                        client.clear();
                        window.location.assign("/login");
                      } catch (e) {
                        setError((e as Error).message);
                      }
                    }}
                  >
                    <LogOut size={15} />
                    退出登录
                  </Button>
                </div>
              </>
            )}
          </div>
          <button
            className="icon-button mobile-nav-toggle"
            aria-label={menu ? "关闭导航" : "打开导航"}
            aria-expanded={menu}
            onClick={() => setMenu(!menu)}
          >
            {menu ? <X size={20} /> : <Menu size={20} />}
          </button>
        </div>
      </header>
      {menu && (
        <button
          className="nav-backdrop"
          aria-label="关闭导航"
          onClick={() => setMenu(false)}
        />
      )}
      <aside className="product-sidebar" aria-label="工作室导航">
        <button
          className="icon-button sidebar-close"
          aria-label="收起导航"
          onClick={() => setMenu(false)}
        >
          <X size={18} />
        </button>
        <nav>
          {[
            { to: "/projects", label: "我的短剧", icon: FolderClosed },
            { to: "/projects/new", label: "新建项目", icon: Plus },
            { to: "/settings", label: "设置", icon: Settings },
          ].map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              className={() =>
                `nav-item ${(to === "/projects" ? location.pathname.startsWith("/projects") && location.pathname !== "/projects/new" : location.pathname === to) ? "active" : ""}`
              }
            >
              <Icon size={20} />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>
        <div className="product-sidebar-foot">
          <span>Reel2Script Studio</span>
          <small>让每一次修订回到原片</small>
        </div>
      </aside>
      <div
        className="product-main"
        id="app-content"
        tabIndex={-1}
        inert={menu ? true : undefined}
      >
        {error && (
          <p className="error global-error" role="alert">
            {error}
          </p>
        )}
        <RouteBoundary resetKey={location.pathname}>
          <Suspense
            fallback={
              <div className="empty-state" role="status">
                正在打开页面…
              </div>
            }
          >
            <Routes>
              <Route path="/" element={<Navigate to="/projects" replace />} />
              <Route
                path="/login"
                element={<Navigate to="/projects" replace />}
              />
              <Route path="/projects" element={<MyProjects />} />
              <Route path="/projects/new" element={<NewProject />} />
              <Route path="/projects/:projectId" element={<ProjectLayout />}>
                <Route index element={<ProjectOverview />} />
                <Route path="episodes" element={<ProjectEpisodes />} />
                <Route path="characters" element={<ProjectCharacters />} />
                <Route
                  path="export"
                  element={<ProjectExport userId={user.id} />}
                />
                <Route path="settings" element={<ProjectSettings />} />
                <Route path="scripts" element={<SeriesPage />} />
                <Route path="activity" element={<ProjectActivity />} />
                <Route
                  path="import"
                  element={<BatchImportPage userId={user.id} />}
                />
                <Route
                  path="episodes/new"
                  element={<BatchImportPage userId={user.id} singleFile />}
                />
              </Route>
              <Route
                path="/projects/:projectId/episodes/:episodeId/editor"
                element={<StudioPage />}
              />
              <Route
                path="/projects/:projectId/episodes/:episodeId/processing"
                element={<StudioPage />}
              />
              <Route
                path="/studio/:projectId/:episodeId"
                element={<LegacyStudio />}
              />
              <Route
                path="/settings"
                element={<AccountSettings user={user} />}
              />
              <Route path="/guide" element={<GuidePage />} />
              <Route
                path="/episodes"
                element={<Navigate to="/projects" replace />}
              />
              <Route
                path="/activity"
                element={<Navigate to="/projects" replace />}
              />
              <Route
                path="*"
                element={
                  <main className="product-page">
                    <div className="empty-state">
                      <FolderClosed size={30} />
                      <h1>没有找到这个页面</h1>
                      <Button asChild>
                        <Link to="/projects">
                          返回我的短剧
                          <ArrowRight size={14} />
                        </Link>
                      </Button>
                    </div>
                  </main>
                }
              />
            </Routes>
          </Suspense>
        </RouteBoundary>
      </div>
    </div>
  );
}
function Login({ onLogin }: { onLogin: () => void }) {
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [visible, setVisible] = useState(false);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError("");
    const data = new FormData(e.currentTarget);
    try {
      const result = await api<{ csrf_token: string }>("/auth/login", {
        method: "POST",
        body: { email: data.get("email"), password: data.get("password") },
      });
      setCsrf(result.csrf_token);
      onLogin();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="login">
      <section className="login-story">
        <Link to="/" className="login-brand">
          <Logo />
        </Link>
        <div className="login-story-body">
          <span className="login-kicker">短剧创作的下一道工序</span>
          <h1>
            从成片，
            <br />
            回到剧本。
          </h1>
          <p>
            把对白、人物与场次整理成清晰的文字，
            <br />
            让每一次修订都能回到原片。
          </p>
          <div className="login-workflow" aria-label="整理工作流程">
            <div>
              <Film size={22} />
              <span>导入原片</span>
            </div>
            <ArrowRight size={14} />
            <div>
              <Layers3 size={22} />
              <span>对应字幕</span>
            </div>
            <ArrowRight size={14} />
            <div>
              <Clapperboard size={22} />
              <span>整理剧本</span>
            </div>
          </div>
        </div>
        <div className="login-story-foot">
          <span>REEL → SCRIPT</span>
          <small>为专注故事的人准备</small>
        </div>
      </section>
      <section className="login-form-side">
        <div className="login-mobile-brand">
          <Logo />
        </div>
        <form onSubmit={submit}>
          <div className="login-form-heading">
            <span className="eyebrow">欢迎回来</span>
            <h2>登录工作室</h2>
            <p>继续整理你的下一集。</p>
          </div>
          <label>
            邮箱
            <input
              autoFocus
              type="email"
              name="email"
              autoComplete="username"
              placeholder="you@studio.com"
              required
              disabled={busy}
            />
          </label>
          <label>
            密码
            <div className="password-field">
              <input
                aria-label="密码"
                type={visible ? "text" : "password"}
                name="password"
                autoComplete="current-password"
                required
                disabled={busy}
                placeholder="输入账户密码"
              />
              <button
                type="button"
                className="icon-button"
                aria-label={visible ? "隐藏密码" : "显示密码"}
                onClick={() => setVisible(!visible)}
              >
                {visible ? <EyeOff size={17} /> : <Eye size={17} />}
              </button>
            </div>
          </label>
          {error && (
            <p role="alert" className="error">
              {error}
            </p>
          )}
          <Button type="submit" disabled={busy}>
            {busy ? <LoaderCircle size={16} className="spinning" /> : null}
            {busy ? "正在登录…" : "登录工作室"}
            <ArrowRight size={16} />
          </Button>
          <p className="login-invite">
            使用受邀账户登录。需要开通账户，请联系工作室管理员。
          </p>
        </form>
        <small className="login-privacy">素材与剧本仅对你的账户开放</small>
      </section>
    </main>
  );
}
