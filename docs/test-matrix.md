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

## 本轮结果

干净环境：157 pytest、45 Vitest、ruff、tsc/Vite、OpenAPI/类型一致性、SQLite 迁移往返与应用 liveness 通过；Gitleaks 文件树扫描及修复后 Python/npm 依赖审计无命中。网络连接禁止由测试 fixture 执行，队列准入配置为显式测试值，不读取私人 .env。

## 未验收

真实 Docker/VPS/TLS、人工真值集准确率、200 集模型吞吐、500MiB 上传极限、所有平台兼容性与完整二进制许可审计。不得从 Git 推送或 CI 通过推断生产成功。
