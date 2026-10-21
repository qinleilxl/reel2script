# Reel2Script Studio

将视频整理为可校对、可导出的剧本工作台。支持分集导入、流式生成、视频定位、角色管理、对白与动作编辑，以及整部剧本阅读。

**非商业源码可用 · 早期版本 · 自行部署**

本项目使用 [PolyForm Noncommercial 1.0.0](LICENSE)：允许许可证范围内的非商业使用、修改和再分发；商业使用需另行取得许可。第三方组件适用各自许可证。参见 [许可说明](docs/licensing.md)。

## 当前功能

- 项目与剧集管理；多视频并行上传、暂停后重新关联原文件、失败重试、排序确认。
- 阿里云百炼 Qwen Omni 真实流式生成；跨集人物上下文与稳定角色引用。
- 视频播放与段落定位；当前稿自动保存、冲突检测、会话撤销与重做。
- 对白、内心 OS、画外音与动作描述；OCR 用字分歧对照及人工局部替换。
- 项目角色库、整部连续阅读；DOCX、TXT、SRT、JSON 导出。
- 私有 R2 存储、任务检查点恢复、删除清理、加密备份工具。

每集只有一个当前稿。明确确认重新生成后，生成成功会替换当前稿，包括手工修改。旧快照仅用于历史兼容，不提供候选采用或人工锁产品流程。

## 技术栈

React / Vite / TypeScript · FastAPI / Pydantic v2 / SQLAlchemy / Alembic · PostgreSQL / Celery / Redis · FFmpeg / RapidOCR · 私有 Cloudflare R2 · Docker Compose / Caddy

## 快速启动：Docker Compose

需要 Docker Engine 和 Compose v2、可用的百炼模型账号、私有 R2 桶及对应凭据。默认使用本机 `http://localhost`；请确保 80/443 端口可用。

```bash
cp infra/.env.example infra/.env
chmod 600 infra/.env
# 编辑 infra/.env：替换数据库密码、SESSION_SECRET，配置百炼和 R2。
# DATABASE_URL 内的密码须与 POSTGRES_PASSWORD 一致；特殊字符须 URL 编码。
# 可用 openssl rand -hex 32 生成 SESSION_SECRET。
docker compose --env-file infra/.env -f infra/compose.yaml up -d --build
docker compose --env-file infra/.env -f infra/compose.yaml exec api python scripts/create_user.py you@example.com
```

在 R2 配置与 `PUBLIC_WEB_ORIGIN` 一致的 CORS 来源，模板见 [infra/r2-cors.example.json](infra/r2-cors.example.json)。打开 `http://localhost`，使用刚创建的账户登录；没有默认生产账户，也没有开放注册。

配置缺失会明确失败，不返回虚构识别结果。上传与排序不调用模型；生成需要明确确认，可能产生模型费用。视频及任务输入会通过私有 R2 与百炼处理，参见 [数据与模型说明](docs/data-and-models.md)。

> 隔离 Ubuntu runner 与 macOS Colima/ARM64 的真实 Compose 启动、重启、清理及加密备份恢复已通过；VPS/TLS、人工真值准确率和极限容量仍待验收。结果与边界见 [测试矩阵](docs/test-matrix.md)。

## 使用流程

创建项目 → 导入视频 → 调整顺序与标题 → 确认生成 → 视频对照与编辑 → 导出。

烧录 OCR 为辅助观察，时间和用字对照均需人工判断。0 条待确认不代表逐字正确。单 PUT 小文件暂停后恢复会重新上传；multipart 才能复用有效分片，刷新后均需重新选择原文件。

## 文档

- [部署、配置与恢复](docs/deployment.md)
- [macOS Docker 安装与本机验收](docs/local-docker-2026-10-21.md)
- [开发与测试](docs/development.md)
- [工程优化与验收](docs/optimization-2026-10-21.md)
- [架构和安全边界](docs/architecture.md)
- [数据与模型](docs/data-and-models.md)
- [剧本格式](docs/screenplay-format.md)
- [界面规范](docs/ui-style-guide.md)
- [当前进度](docs/progress.md) / [测试矩阵](docs/test-matrix.md)
- [贡献指南](CONTRIBUTING.md) / [安全报告](SECURITY.md) / [更新记录](CHANGELOG.md)

## 当前限制

默认字幕工作流暂停独立 ASR、VAD、自动审核和第二视觉。未完成逐句人工真值集、200 集真实吞吐、500MiB 极限上传及生产部署验收；不承诺识别准确率、稳定耗时或人民币硬预算。未配置价格时费用显示未知。

仅处理有权使用的素材。不提供绕过登录、付费或 DRM 的下载功能；通用 yt-dlp 适配未启用。不要把实际媒体、凭据、签名链接或完整供应商响应放入 Issue、PR 或公开日志。
