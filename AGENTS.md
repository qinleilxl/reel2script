# Reel2Script Studio 工程约束

## 产品与实现

- React/Vite/TypeScript、FastAPI/Pydantic v2/SQLAlchemy/Alembic、Celery/Redis/PostgreSQL、FFmpeg、私有 R2、Compose/Caddy。
- 每集一个 CurrentScript，编辑原位保存；确认重新生成成功直接替换，包括手工修改。旧 ScriptVersion 仅历史兼容，不增加人工锁或候选采用流程。
- 不新增素材授权范围、授权勾选或 authorized 请求必填，不伪造授权声明。素材使用责任见 README 与数据说明。
- 默认 subtitle_timeline：字幕定文字，音画辅助判断归属；暂停独立 ASR/VAD/自动审核/第二视觉。不使用 Mock Provider 冒充真实识别，合成数据仅限显式测试。
- 未校准烧录 OCR 只作辅助时间/用字观察；不自动覆盖正文、推定人物、创建自动通过结论或宣称真值准确率。
- 整数毫秒、半开时间区间，允许重叠。保留原始观察与 original_text；不能补造人物、内心或动作。
- 阅读、流式与导出遵循 docs/screenplay-format.md；项目角色库保留，不增加项目场景库。
- 上传/排序不调用模型；生成必须显式确认。失败重试复用匹配检查点，不因只读验收重发付费模型。

## 安全与协作

- 所有对象校验 owner；写入保留 CSRF、Origin、业务幂等与 revision 409；Worker 发布校验有效租约。
- `.env`、var/、媒体、数据库、供应商响应、签名 URL、私钥和私人验收材料不得提交或放入 Docker 构建上下文。
- 默认测试不能依赖私人账户或素材，不能调用外部模型或 R2；真实集成测试须显式 opt-in。
- 保留现有数据迁移，禁止为清理源码而重置用户数据库或私有存储。
- 本项目为 PolyForm Noncommercial 1.0.0 源码可用软件，不宣称 OSI 开源或允许商业使用。第三方许可证独立适用。
- 界面间距入口 apps/web/src/ui-tokens.css，约束见 docs/ui-style-guide.md。

## 验证与文档

- 后端：`.venv/bin/pytest`、`.venv/bin/ruff check services scripts tests`。
- 前端：`npm --prefix apps/web test`、`npm --prefix apps/web run build`。
- OpenAPI：`PYTHONPATH=services/api .venv/bin/python scripts/export_openapi.py`，随后 `npm --prefix apps/web run generate:api`。
- 公开检查：`.venv/bin/python scripts/check_public_release.py`。
- 更新 docs/progress.md 与 docs/test-matrix.md。区分离线、浏览器、模型/R2、Docker/VPS 证据；历史验收不冒充本轮复验。
- 公开版整理不授权新增付费模型请求或私人视频上传。远端推送、CI 和生产部署分别报告。

## 工程优化约束

- 工作台单段保存采用增量响应和稳定重试键；保留完整响应兼容、owner/CSRF/revision 与业务幂等。到期编辑重放只返回 410，不重做写入。
- 预算默认 observe；enforce 必须显式配置预留/费率。未知费用不能当零或自动释放；核对需依据供应商账单明确操作。
- PG 并发仅在独立 r2s_test_* 测试库执行。Compose 验收必须显式隔离，不读私人媒体/凭据，不调用真实模型/R2。
- 评测以人工真值为前提；目前未提供，合成评测通过不表示真实准确率。配置/证据见 docs/optimization-2026-10-21.md。

- 2026-10-21：169 pytest/53 Vitest/6 项真实 PG/6 项真实 Chrome 通过；隔离 Compose/加密 PG 恢复已通过，真实准确率/VPS/TLS 仍未验收。当前稿与计量不变，源代码推送和具体 SHA 的 CI 状态分别核对。
- 本机 Docker 追加：Desktop vmnetd 被拦截，使用 Colima/ARM64 真实 Docker Engine 完成干净构建、迁移/6服务、完整容器重建保留数据、浏览器登录/详情、Worker/FFmpeg/CPU OCR、合成导出与加密 PG 恢复。不得声称 Desktop 已修复或关闭防护；端口冲突可用 HTTP_PORT/HTTPS_PORT/API_PORT/WEB_BIND_ADDRESS，两个 origin 必须同步。隔离实例 0 供应商模型/R2；原5稿/旧快照/39计量不变。记录 docs/local-docker-2026-10-21.md。
