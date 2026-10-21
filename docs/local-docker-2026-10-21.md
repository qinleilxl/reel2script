# macOS 本机 Docker 部署

## 安装引擎

macOS 可使用 Docker Desktop，或用 [Colima](https://github.com/abiosoft/colima) 运行 Linux Docker Engine。本机遇到 Docker Desktop 的 `com.docker.vmnetd` 系统拦截，官方安装器也报启动超时，因此采用 Colima；未关闭系统防护，Desktop 修复不作为通过项。

```bash
brew install colima docker docker-compose docker-buildx
colima start reel2script --cpus 4 --memory 6 --disk 40 --vm-type vz \
  --mount none --runtime docker --activate=false --ssh-config=false

# 单独客户端配置，不改已有 Docker context 或镜像仓库凭据。
mkdir -p var/docker-client
export DOCKER_CONFIG="$PWD/var/docker-client"
printf '%s\n' '{"auths":{},"cliPluginsExtraDirs":["/opt/homebrew/lib/docker/cli-plugins"]}' > "$DOCKER_CONFIG/config.json"
chmod 600 "$DOCKER_CONFIG/config.json"
export DOCKER_HOST="unix://$HOME/.colima/reel2script/docker.sock"
docker info
docker compose version
```

此示例适用于 Apple Silicon 的 Homebrew 默认路径。Intel Mac 请使用 `$(brew --prefix)/lib/docker/cli-plugins` 对应路径。40GiB 为虚拟磁盘容量设置；镜像和数据卷会实际占用宿主磁盘。首次下载较慢时，Colima 支持 `--downloader curl`。

## 首次启动

按 [部署文档](deployment.md) 复制模板、配置随机数据库密码及 SESSION_SECRET 后运行 Compose。仅登录和项目管理可不配置百炼/R2；视频上传、识别及云端导出需要真实配置。

已有开发服务占用 8000 时，在 infra/.env 添加：

```dotenv
HTTP_PORT=8080
HTTPS_PORT=8443
API_PORT=18000
WEB_BIND_ADDRESS=127.0.0.1
PUBLIC_WEB_ORIGIN=http://localhost:8080
API_PUBLIC_ORIGIN=http://localhost:8080
```

```bash
docker compose --env-file infra/.env -f infra/compose.yaml up -d --build --wait
docker compose --env-file infra/.env -f infra/compose.yaml exec api python scripts/create_user.py you@example.com
docker compose --env-file infra/.env -f infra/compose.yaml ps
```

打开 `http://localhost:8080`，使用自行创建的账号登录。只启动 HTTP 不表示已经配置 TLS。

保留数据暂停服务使用 `docker compose --env-file infra/.env -f infra/compose.yaml down`；再次执行 up 即可。`down --volumes` 会删除数据库等数据卷，不用于日常停机。重启电脑后先执行 `colima start reel2script`，再设置上方客户端变量并执行 Compose up。

## 可重复隔离验收

在**全新独立源码目录**运行以下脚本；它拒绝覆盖已有 infra/.env，生成临时凭据和随机 Compose 项目，不读取私人媒体或供应商配置。

```bash
python3 scripts/compose_smoke.py --confirm-disposable \
  --http-port 8080 --https-port 8443 --api-port 18000 --keep-running
```

默认测试结束删除自己的临时容器与数据卷；只有全部通过且指定 `--keep-running` 才保留。报告为 var/compose-acceptance.json，保留实例的账号在权限 0600 的 var/compose-accounts.private.json。两者均不提交。合成正文仅用于四格式导出测试，不能当作识别结果。

本机实际验收结果见 [测试矩阵](test-matrix.md)。Docker 启动验收不替代真实模型/R2、人工准确率、VPS/TLS 和极限容量验收。

## 2026-10-21 实际结果

macOS Apple Silicon：Colima 0.10.3、Docker CLI 29.9.1、Docker Engine 29.5.2（Linux aarch64）、Compose 5.6.0。专用虚拟机 4 CPU/6GiB/40GiB，无宿主目录挂载；本机回环 8080/8443/18000，原开发服务继续运行。

| 检查 | 结果 |
| --- | --- |
| 干净源码首次镜像构建、PG/Redis、迁移、API/Worker/Scheduler/Caddy | 通过；迁移退出 0，6 个常驻服务运行 |
| 登录、CSRF、业务幂等、owner 隔离、缺素材拒绝生成 | 通过 |
| API/Worker/Scheduler 重启与空项目异步清理 | 通过 |
| 官方 create_user.py 初始化账号 | 通过 |
| Compose down 后保留数据卷重新 up | 本次 24.2 秒就绪；账号、会话、项目和表行数保留，单次结果不作为 SLA |
| FFmpeg、ARM CPU RapidOCR 空白合成帧推理 | 通过；不代表字幕准确率 |
| TXT/SRT/DOCX/JSON 合成正文导出 | 通过；未调用真实识别 |
| PG dump → age 加密/解密 → 新库恢复 | 全部表行数一致；临时密钥及恢复库已删除，无 R2 写入 |
| 真实 Chrome 登录、项目列表、详情刷新 | 通过；本次捕获 warn/error 为空 |

首次构建暴露出依赖下载问题：容器直连下载停顿、HTTP 代理连接中断，以及 RapidOCR wheel 截断后哈希失败。使用本机既有代理、官方 Debian HTTPS 源及固定 pip 26.2.2 的下载重试/续传后完成构建。没有跳过证书或包哈希校验，未更改依赖锁文件。pip 参数见 [官方文档](https://pip.pypa.io/en/stable/cli/pip/#cmdoption-resume-retries)。代理设置仅在忽略的隔离客户端配置中，未修改系统代理，也未纳入源码。

验收实例未配置真实模型/R2，供应商模型计量及媒体资产均为 0。原开发环境配置、5 份当前稿哈希、旧快照数量、39 条模型计量保持不变。本机私有报告和测试账号位于忽略的 var/local-docker-2026-10-21/，不发布。
