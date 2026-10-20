# 公开发布检查

本次目标：清理个人配置依赖和私人记录，以独立根提交替换远端 main 历史；保留当前功能、数据迁移及本机运行数据。仓库可见性与 Git 历史改写分别核验。

- 旧 Git 历史和整理前完整源码保存在忽略的本地私有备份中。
- 原型原件、私人试点报告、一次性验收脚本已本地归档，不加入发布树。
- 采用未修改的 PolyForm Noncommercial 1.0.0；原创源码允许非商业使用、修改与再分发，商业用途需另行许可。
- 公开入口不依赖私人视频、真实任务 ID 或当前机器账户。
- 普通测试不调用模型/R2；本轮不重跑付费生成。

## 本轮已执行

- 独立干净源码检出中，新建 Python 3.12 虚拟环境、从锁文件安装依赖，pip check 通过；157 pytest、ruff 通过。
- Node 24 全新 npm ci 后，45 Vitest、tsc/Vite 构建通过。
- SQLite 空库 Alembic upgrade/downgrade/upgrade 通过；独立应用 /health/live 返回 200，未将此当作 PG/Redis readiness。
- OpenAPI/TypeScript 重新生成与基线一致；公开内容扫描无发现。
- Gitleaks 8.30.1 对待发布完整文件树扫描无发现；旧历史的唯一告警为文档幂等键示例，不是认证密钥，该文档已归档。
- pip-audit 发现原 cryptography 47.0.0 的已知漏洞；锁文件升级到 50.0.2 后复审无已知漏洞。npm audit 无已知漏洞。漏洞查询结果仅代表本次数据库快照。
- 97 个非测试业务源码文件与整理前逐个哈希比较一致；未新增模型请求、媒体上传或 R2 写入，未修改运行环境和用户数据。
- 真实 E2E 默认明确 SKIPPED；本轮没有重新执行浏览器/模型/R2 验收。

存在上游 TestClient 弃用提示及 SQLite unnamed CHECK 迁移警告；生产使用 PostgreSQL。真实 Docker/VPS/TLS、真值准确率与极限容量未完成验收。远端 CI 状态以本提交对应 Actions 记录为准。

远端分支历史清空不保证服务器旧对象、第三方克隆、PR 引用或缓存被物理删除；不以 force push 作为秘密撤销手段。
