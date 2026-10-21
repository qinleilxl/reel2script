# 工程优化与验收

## 已实现

| 范围 | 改动 | 验证 |
| --- | --- | --- |
| 编辑保存 | 工作台 PATCH 使用 `response_mode=delta`，只传变化对象；同一不确定保存复用幂等键，校验基础 revision；原完整响应兼容 | 合成大证据量响应、冲突/重放、实际编辑组件回归 |
| PostgreSQL 并发 | 独立测试库覆盖双窗 revision、同键重放、owner 配额、预算预留、删除与发布竞态、失租约预览 | 本机真实 PostgreSQL 6 项通过，不读写业务库 |
| 播放同步 | 时间区间索引保留重叠与原顺序；暂停/结束/后台页停止逐帧循环，seek/timeupdate 继续同步；无活动任务时停止定时查询 | Vitest 与显式合成 CPU 基准 |
| 质量评测 | 支持字幕卡片/自然轮次多对多重叠组、CER、角色/发声字符对齐、组边界误差、可选动作指标与人工耗时 | 合成反例回归；目前没有人工真值集，真实准确率未验收 |
| 预算 | 调用前原子预留、按 owner/project/run 汇总；成功结算、超时/失租约保守保留未知费用；旧未知费用可明确核对 | SQLite 逻辑、真实 PG 并发，未调用模型 |
| 列表 | 项目筛选/计数/分页下推 SQL，相关聚合限定 owner，新增查询索引 | 75 项目分页/字面搜索/跨 owner 测试 |
| 运维 | 有界清理过期会话/登录尝试/编辑响应；保留付费业务幂等键；请求耗时/状态日志；账户运行状况与队列/空间/清理告警 | owner、到期重放、保留策略与运维接口测试 |
| 模块 | 项目页面按职责拆分，工作台时间轴/正文列表、导入行独立；路由按需加载、加载失败可恢复 | TypeScript/Vite/Vitest、6 项真实 Chrome 回归 |
| Compose | 隔离容器验收工作流：迁移/就绪、登录/CSRF/幂等/owner、缺素材明确失败、重启、Worker 空项目清理、四格式合成导出、真实 PG age 备份恢复 | GitHub Ubuntu runner 实际通过；追加 macOS Colima/ARM64 本机验收通过，见 [记录](local-docker-2026-10-21.md) |

## 本机基准的边界

`scripts/benchmark_save.py`：100 段正文与 1,100 条显式合成证据，完整响应 321,739 B，单段增量 606 B。只减少传输与幂等响应体；当前稿仍按完整快照校验与保存，不宣称数据库整体写放大已消失。

`node scripts/benchmark_ui.mjs`：10,000 段/10,000 次查询，结果与全扫完全一致；一次本机观测全扫约 400.6ms、索引约 4.3ms。不是浏览器 FPS、生产吞吐或模型加速承诺；极端全部重叠区间仍需扫描命中项。

本轮构建主入口从 455.77 kB（gzip 141.05）降至 358.94 kB（gzip 113.32）；页面分片在进入对应路由时加载，不表示总下载体积同幅减少。

## 升级

先备份，停止活动调用并等待退出，应用 `0007_runtime_optimization` 后再重启 API、Worker、Scheduler。迁移增加预算表、可空费用引用、编辑重放到期与索引，不重置当前稿或模型历史。旧幂等记录不自动过期。

```bash
alembic -c services/api/alembic.ini upgrade head
```

## 预算与费用核对

默认 `MODEL_BUDGET_MODE=observe`，仅记录，不改变缺失费率时原流程。启用 `enforce` 需要同时填写 `OMNI_CALL_RESERVATION_CNY`、`PRICE_VERSION` 和完整 `MODEL_UNIT_PRICES`。可设置 `OWNER_MODEL_BUDGET_CNY`、`PROJECT_MODEL_BUDGET_CNY`，单任务仍应用已有费用上限。各上限按累计记录计算，不是每日/月度额度，也不自动重置。

enforce 在调用前锁 owner/project/run，将已知费用和所有并发预留一起检查；任一相关历史费用未知则拒绝新请求。请求发出后失败、超时、租约变化、原始响应落存失败均不能假定免费，未知预留不自动释放。预留是部署者配置的估计额，不能保证供应商最终账单不超过上限。

需核对真实供应商账单后，通过当前登录账户的接口处理：

- `GET /api/v1/budget-reservations`：最多 100 条待核对记录及总数。
- `POST /api/v1/budget-reservations/{id}/reconcile`：新预留未知账。
- `POST /api/v1/model-usages/{id}/reconcile`：旧无预留的未知账。

POST 体为 `{"amount_cny":"1.250000","note":"供应商账单核对说明及依据"}`，必须具有 CSRF、正确 Origin 和稳定 Idempotency-Key；仅允许当前 owner 核对一次，记录来源为用户核对，不伪称供应商认证账单。运行状况面板只读，不会自动核销未知费用。删除正文清除核对说明文字，保留金额与业务墓碑。

## 保留和监控

`EDIT_REPLAY_RETENTION_DAYS=7`：仅新单段 PATCH 的响应体到期；到期后返回 410，保留 key/hash 墓碑，不重新执行。付费生成、导入/确认、导出等键不自动删除。已过期一天的会话、超过一天的登录尝试按 `MAINTENANCE_BATCH_SIZE=500` 有界清理，不能影响 15 分钟限流窗口。维护独立事务运行，避免与准入锁顺序交错。

`GET /api/v1/operations/status` 限当前 owner，提供任务状态、最早排队、模型阶段耗时、清理失败、磁盘与预算。空间属于服务共享磁盘；不包含其他用户的任务或正文。日志只记录 route 模板、request ID、状态和耗时，不记录 query/body、素材 URL 或供应商内容。外部监控可用此接口及健康检查；没有配置外部告警推送。

## 离线质量评测

```bash
PYTHONPATH=services/api python scripts/evaluate.py /path/to/manifest.json --output var/evaluation.json
```

manifest 是列表，每项包括 `id`、`truth_json`、`candidates`（名称到本地 JSON 路径），以及可选 `manual_seconds`（名称到实际人工耗秒）。路径相对执行目录。真值必须显式声明 `human_labelled: true`，正文含 `type/text/start_ms/end_ms`，角色使用 characters 或 character_name，发声使用 delivery；动作仅在 `annotations.actions=true` 时计分。人工时间必须实际测量，工具不会推算节省时长。

CER 保留插入/遗漏代价；角色/发声指标仅针对匹配且时间重叠的字符，应与字符覆盖率一起读。dialogue_coverage 表示至少匹配一个字符的参考轮次比例，不代表整句正确。组端点误差不代表内部字级对时；动作以重叠+文字相似度作规则匹配，不是语义真值判定。没有人工真值时只验证评测代码，不发布真实准确率。

## 可重跑的环境验收

```bash
# 显式管理员连接，只创建并最终删除随机 r2s_test_* 库。
R2S_TEST_POSTGRES_ADMIN_DSN='postgresql+psycopg://USER:PASSWORD@HOST/postgres' python scripts/run_pg_tests.py
# 在没有 infra/.env 的干净检出中，需 Docker Compose 与空闲 80/443/8000。
python3 scripts/compose_smoke.py --confirm-disposable
```

Compose 使用随机项目、临时账号/密码与专属卷，最后仅销毁该项目资源。备份/导出只在隔离环境中完成，无真实素材、模型请求或 R2 写入；四格式仅验证可生成/解析，不等于 Word 视觉排版或真实云端导出验收。VPS/TLS、私有 R2 故障注入、人工真值、200 集/500MiB 极限仍需部署者真实验收。

## 本轮实际本机结果

169 pytest、53 Vitest、6 项独立真实 PG 并发测试通过；Pillow 13.0.0 / certifi 2026.10.19 / cryptography 50.0.2 已同步到本机，pip check 通过。费用核对未写入私人账单，未调用模型。6 项真实 Chrome 回归覆盖创建/设置、拆分路由/运行状况、手机导航、真实已有稿播放定位/阅读投影/手机编辑器重开、空集不请求正文。手机再次点击同一已选条目不能重开侧栏的问题已修复。旧测试地址报告指向已删除项目，保留旧报告，通过 R2S_LIVE_REPORT_FILE 显式选择有效已有稿重验。

本机业务库已升级到 0007，原有 5 份当前稿哈希、旧快照数量及 39 条模型计量不变；验收空项目均经产品删除流程清理，0 活动任务。没有新增模型请求或私人视频上传。

## 容器与远端证据

[实际 Compose 验收](https://github.com/qinleilxl/reel2script/actions/runs/39529671017) 已通过全部隔离检查。真实启动暴露并修复 Caddy request_body 行内区块语法问题，镜像构建新增 caddy adapt 检查；Compose 去除重复 init，由镜像已有 tini 负责子进程回收。请求日志关闭 Uvicorn 原始 URL 输出，应用日志保留 route 模板/耗时，不含查询内容。安全审计与后端/前端 CI 同时通过，最终提交后的状态仍需按对应 SHA 核对。

Caddy 语法依据：[官方 blocks 规则](https://caddyserver.com/docs/caddyfile/concepts#blocks)。VPS/TLS、真实 R2 故障/付费识别和人工真值不包含在该隔离验收中。
