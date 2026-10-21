# 当前进度

2026-10-20：公开版基线已整理。当前业务包含项目/剧集/角色管理、导入排序确认、当前稿编辑、流式生成、视频校对、OS/VO/动作、字幕用字对照与四格式导出。公开文档以当前行为为准。

私人试点记录、原始设计资料和旧开发流水账已保存在本机忽略目录，不随源码分发。Git 历史由整理后的独立根提交开始；远端推送与 Actions 状态需分别核对。

本轮没有新增模型、私人视频上传或 R2 写入。测试结果与未验证边界见 [测试矩阵](test-matrix.md)。生产部署、人工真值集、200 集真实吞吐、500MiB 极限验收尚未完成。

本轮干净环境通过 157 pytest、45 Vitest、ruff、tsc/Vite、OpenAPI 一致性、SQLite 迁移往返与 liveness；更新后的 Python/npm 锁文件审计无已知漏洞。详细证据边界见 [公开发布检查](public-release.md)。

2026-10-21：已落实增量保存/稳定重试键、真实 PG 并发回归、播放区间索引与暂停停循环、SQL 分页、预算预留/核对、保留维护/运行状况、页面拆分/路由按需加载和离线多对多评测。具体配置与边界见 [工程优化](optimization-2026-10-21.md)。本机 169 pytest、53 Vitest、6 项独立真实 PG 并发测试、ruff、tsc/Vite、OpenAPI 通过。隔离 Compose 容器工作流已实际通过；用户确认没有人工真值集，真实准确率不标记通过。

2026-10-21 本机追加：6 项真实 Chrome 回归通过；业务库 0007 升级后 5 份原稿哈希、旧快照数量及 39 条模型计量不变。Pillow/certifi 修复版本与本机依赖同步，pip check 通过。手机重开同一条目侧栏已修复。真实准确率仍未验收。

容器验收追加：独立 GitHub Ubuntu runner 上 Caddy/API/PG/Redis/Worker/Scheduler、重启、空项目删除、四格式合成导出、age 加密 PG 备份恢复均通过（[运行记录](https://github.com/qinleilxl/reel2script/actions/runs/39529671017)）。0 模型/媒体存储；不等于 VPS/TLS 或真实 R2/质量验收。

本机 Docker 追加：Desktop 的 vmnetd 被系统拦截且官方安装器超时，改用 Colima 运行真正的 Linux ARM64 Docker Engine；未绕过系统防护。干净源码构建、全套 Compose、账号初始化、重启、完整 down/up 数据保留、Worker、FFmpeg/CPU OCR、合成四格式导出、加密 PG 恢复及真实 Chrome 登录/项目详情刷新通过。修复宿主端口可配置与依赖下载重试/续传；细节见 [本机 Docker 记录](local-docker-2026-10-21.md)。原 5 份当前稿/旧快照/39 条计量与开发配置未变，0 新增供应商模型请求/R2 写入。Desktop 修复、VPS/TLS 和真实云端闭环不计为通过。
