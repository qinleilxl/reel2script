# 开发与测试

需要 Python 3.12、Node.js 24、FFmpeg/ffprobe。运行真实服务还需要 PostgreSQL 17 与 Redis 7。默认离线测试不需要云端配置。

## 安装

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r services/api/requirements.lock
npm --prefix apps/web ci
```

## 本机真实服务

```bash
cp infra/.env.development.example infra/.env
chmod 600 infra/.env
# 编辑真实 R2/百炼配置。不要复用生产账户或数据。
.venv/bin/python scripts/local_runtime.py setup
.venv/bin/python scripts/local_runtime.py migrate
.venv/bin/python scripts/local_runtime.py account
# 分别在终端运行：
.venv/bin/python scripts/local_runtime.py api
.venv/bin/python scripts/local_runtime.py worker
.venv/bin/python scripts/local_runtime.py scheduler
npm --prefix apps/web run dev
```

setup 从 PATH 查找 PostgreSQL；macOS 可自动读取 `brew --prefix postgresql@17`。也可设置 `R2S_PG_BIN` 为含 initdb/pg_ctl/psql/createdb 的目录。新本地集群角色默认为 app，可用 `R2S_LOCAL_DB_USER` 修改；已有 var/local.env 和数据库角色保持不变。

隔离本地端口为 PostgreSQL 55432、Redis 56379、API 8000、Vite 5173，均绑定回环。账号密码由 account 命令随机创建并保存到忽略的 var/local-account.json（0600），没有公开默认密码。setup 不下载 Tesseract 权重，默认 OCR 为 RapidOCR；如改用 Tesseract，请自行安装语言包并配置 TESSDATA_PREFIX。

脚本会读取 infra/.env，再由 var/local.env 覆盖本地数据库、会话和工作目录。只在开发环境使用，不把该文件复制到生产。

## 默认检查

```bash
.venv/bin/ruff check services scripts tests
.venv/bin/pytest
PYTHONPATH=services/api .venv/bin/python scripts/export_openapi.py
npm --prefix apps/web run generate:api
npm --prefix apps/web test
npm --prefix apps/web run build
.venv/bin/python scripts/check_public_release.py
```

pytest 使用独立临时数据库和显式合成 fixture，不能将它表述为真实模型准确率验收。CI 另在独立 PostgreSQL 执行迁移往返。修改 API 后同时提交 docs/openapi.json 与生成的 schema.d.ts。

## 真实浏览器测试（显式开启）

```bash
cd apps/web
npx playwright install chromium
R2S_RUN_E2E=1 R2S_ACCOUNT_FILE=/private/path/test-account.json npm run test:e2e -- site-navigation.spec.ts
```

R2S_ACCOUNT_FILE 是自有隔离测试账号文件，格式为含 email/password 的 JSON，权限设为 0600；默认回退到本机 var/local-account.json。R2S_BASE_URL 默认 http://localhost:5173，必须与服务 PUBLIC_WEB_ORIGIN 一致。可以设置 PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH 使用已有浏览器，否则使用 Playwright Chromium。

这些测试可能创建、编辑或删除隔离测试项目。部分只读回归还需已有真实结果报告，缺少时应跳过。不要指向生产账户。默认 `npm run test:e2e` 明确输出 SKIPPED，不算浏览器验收通过。

真实上传专项另需 `R2S_RUN_UPLOAD_TESTS=1` 和 `R2S_TEST_VIDEO`；三分片专项需 `R2S_MULTIPART_VIDEO`（满足测试内三分片及长度要求的自有视频）。上传会写入配置的私有 R2；不要在没有该授权时开启。付费模型不属于默认 CI，不为只读验证重复生成。

## 发布检查

全新克隆中先用 `npm ci` 与锁文件安装，不复制私人 var/.env。执行离线检查、迁移和公开内容扫描；真实模型/R2、浏览器、Docker 与生产验收独立记录。不要将旧试点结果或跳过项记作本轮通过。
