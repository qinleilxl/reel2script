# 测试矩阵

## 默认离线检查

| 检查 | 方法 | 外部副作用 |
| --- | --- | --- |
| 后端逻辑与权限 | pytest，独立临时 SQLite/显式合成 fixture | 不读用户 DB，不调用模型/R2 |
| Python 静态检查 | ruff | 无 |
| 前端逻辑 | Vitest | 无 |
| 类型与构建 | TypeScript / Vite | 仅构建产物 |
| 接口一致性 | OpenAPI 导出与 TypeScript 生成后 diff | 无 |
| 公开内容 | check_public_release.py / Gitleaks | 不上传仓库内容 |
| 数据迁移 | CI 临时 PostgreSQL upgrade/downgrade/upgrade | 独立测试 DB |

## 显式真实验收

Playwright 默认不运行真实测试；需要 R2S_RUN_E2E=1。上传需要 R2S_RUN_UPLOAD_TESTS=1 与用户自行提供的素材路径；付费模型需单独的人工操作，不属于默认 CI。缺少私有记录时跳过，不能当作通过。

历史本机曾验证真实上传、流式生成、播放、导出与清理；这些不作为本轮重验次数。公开版整理只执行离线检查和独立干净克隆检查，具体最新结果记录在 [公开发布检查](public-release.md)。

## 2026-10-20 公开基线结果

干净环境：157 pytest、45 Vitest、ruff、tsc/Vite、OpenAPI/类型一致性、SQLite 迁移往返与应用 liveness 通过；Gitleaks 文件树扫描及修复后 Python/npm 依赖审计无命中。网络连接禁止由测试 fixture 执行，队列准入配置为显式测试值，不读取私人 .env。

## 未验收

VPS/TLS、人工真值集准确率、200 集模型吞吐、500MiB 上传极限、所有平台兼容性与完整二进制许可审计。不得从 Git 推送或 CI 通过推断生产成功。

## 2026-10-21 优化回归

- 169 pytest、53 Vitest、ruff、tsc/Vite、OpenAPI 一致性通过。默认离线测试没有模型/R2副作用。
- 独立随机 PostgreSQL 测试库：迁移/模型一致性及 6 项真实并发测试通过，测试库已删除；业务库不参与该测试。
- 显式合成保存体积/区间查询基准通过，不是识别准确率或浏览器 FPS 证明。
- 新 Compose 工作流覆盖真实容器/DB/Redis/Caddy/Worker/加密备份恢复与合成四格式导出，GitHub Ubuntu runner 隔离运行通过。
- 用户确认目前没有人工真值集；评测工具与合成反例通过，真实识别质量未验收。浏览器/运行环境证据另行追加，不沿用旧次数。

2026-10-21 本机追加：6 项真实 Chrome 回归通过；业务库 0007 升级后 5 份原稿哈希、旧快照数量及 39 条模型计量不变。Pillow/certifi 修复版本与本机依赖同步，pip check 通过。手机重开同一条目侧栏已修复。真实准确率仍未验收。

[Compose 实际通过记录](https://github.com/qinleilxl/reel2script/actions/runs/39529671017)：真实容器及 age 加密备份恢复，四格式使用显式合成正文；不调用模型/R2，不代表 VPS/TLS 已验收。

## 2026-10-21 本机 Docker 实跑

macOS Colima + Linux ARM64 Docker Engine：干净源码构建、迁移/6 常驻服务、登录/CSRF/幂等/owner、缺素材拒绝生成、重启、Worker 清理、合成四格式、PG age 加密恢复全部通过。另实跑 create_user.py、完整 down/up 保留数据卷、会话及新登录、Worker pong、FFmpeg 与 CPU OCR 空白合成帧，真实 Chrome 登录与详情刷新通过，捕获 warn/error 为空。完整重建本次 24.2 秒，不作稳定耗时保证。

原开发配置、5 份当前稿、旧快照数量及 39 条计量不变；隔离实例 0 供应商模型计量/媒体资产/R2 写入。Desktop vmnetd 修复未通过，使用 Colima 完成 Docker 部署；没有关闭系统防护。源码本轮仅基础设施/验收脚本/文档变更，ruff、公开检查与 diff 检查另行通过，未把历史 169 pytest/53 Vitest/6 Chrome 当本轮重跑。详见 [本机证据边界](local-docker-2026-10-21.md)。
