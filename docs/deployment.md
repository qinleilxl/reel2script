# 部署与恢复

仓库提供 Compose/Caddy 配置；隔离 Ubuntu runner 的真实容器、重启与加密备份恢复已通过，详见 [工程优化验收](optimization-2026-10-21.md)。VPS/TLS 及真实云端闭环仍待验收。首次部署请先在隔离环境验证，不把本机测试结果当作生产就绪保证。

## 环境配置

| 模板 | 入口 | 用途 |
| --- | --- | --- |
| infra/.env.example | http://localhost | Compose 本机试用 |
| infra/.env.development.example | http://localhost:5173 | Vite + 本机 Python 服务 |
| infra/.env.production.example | https://studio.example.com | 生产参数模板 |

将选定模板复制为 infra/.env，权限设为 0600。PUBLIC_WEB_ORIGIN 必须精确匹配浏览器来源（协议、主机、端口），否则写请求会被 CSRF 拒绝；API_PUBLIC_ORIGIN 用于公开 API 链接。DATABASE_URL 密码须与 POSTGRES_PASSWORD 一致，URL 内特殊字符需编码。

配置私有 R2 端点、桶和最小权限凭据；禁止公共读。R2 CORS 使用真实 Web 来源，模板见 [r2-cors.example.json](../infra/r2-cors.example.json)。单 PUT 和 multipart 都需要 PUT，播放需要 GET/HEAD、Range 与 ETag。不要覆盖同桶其他应用的规则。

百炼配置需使用真实工作空间对应的兼容模式地址和可用模型 ID。缺配置时真实任务明确失败。默认仅 Omni + CPU RapidOCR，不需 ASR 或第二视觉配置；遗留适配器未作为默认流程启用。

## 启动

```bash
cp infra/.env.production.example infra/.env
chmod 600 infra/.env
# 编辑密码、随机 SESSION_SECRET、域名、百炼与 R2。
docker compose --env-file infra/.env -f infra/compose.yaml config --quiet
docker compose --env-file infra/.env -f infra/compose.yaml up -d --build
docker compose --env-file infra/.env -f infra/compose.yaml exec api python scripts/create_user.py you@example.com
```

SESSION_SECRET 使用至少 32 字符随机值，例 `openssl rand -hex 32`。APP_ENV=production，两个 origin 均使用同一真实 HTTPS 域名，SITE_ADDRESS 为该域名。Caddy 监听 80/443，PG/Redis 不发布端口；API 仅向宿主回环发布 8000。不要开放后台数据库、Redis 或私有 R2。

Compose 插值与容器 env_file 不同，所有命令保留 `--env-file infra/.env`。migrate 成功后才启动 API/Worker/Scheduler；Scheduler 只运行一个实例。默认 Worker threads3，模型准入3，上传3文件/3分片；这些是配置上限，不代表已验证容量。

本机端口冲突时，可在 infra/.env 设置 `HTTP_PORT=8080`、`HTTPS_PORT=8443`、`API_PORT=18000`、`WEB_BIND_ADDRESS=127.0.0.1`，并将两个 origin 同时改为 `http://localhost:8080`。这些变量只改变宿主端口；生产部署保持公网 80/443 和真实 HTTPS origin。macOS Docker Engine 安装及隔离启动方法见 [本机 Docker 验收](local-docker-2026-10-21.md)。

## 首次验收

检查 /health/live、/health/ready，创建隔离账号，在浏览器验证登录、上传、prepare、播放/seek/Range、明确生成、编辑/409、四格式导出与删除清理。验证 R2 CORS、签名过期、Worker 中断恢复、磁盘不足和备份恢复。该流程会产生真实存储与模型费用，需明确安排。

## 重试与数据删除

失败任务从匹配检查点恢复；不确定的供应商请求可能已经计费，不能承诺 exactly-once。每集当前稿会在重新生成成功后替换，包括手工修改，确认前请自行导出需要保留的正文。

项目/单集删除后 API 立即不可访问，Worker 异步清理对象。已签发 URL 可能到 TTL 或对象删除前仍有效；失败清理需查看任务并重试。备份保留期由部署者制定，不随正文删除自动保证立即移除所有备份。

## 加密备份

```bash
# BACKUP_AGE_RECIPIENT 配置 age 公钥；私钥保留在独立安全位置。
docker compose --env-file infra/.env -f infra/compose.yaml run --rm --no-deps api python scripts/backup.py backup
# 恢复前创建全新空数据库，不覆盖活动库。
docker compose --env-file infra/.env -f infra/compose.yaml run --rm --no-deps -v /private/age.key:/run/age.key:ro api python scripts/backup.py restore --key backups/REPLACE.dump.age --identity /run/age.key --target-db reel2script_restore
```

脚本将 PG dump 经 age 加密后写入私有 R2 backups/；恢复拒绝同名活动库。完成后核对表数/行数、权限和抽样媒体，再考虑切换。备份与恢复会读写真实数据，不作为默认检查运行。systemd 示例为 infra/reel2script-backup.service/.timer，启用前按安装目录调整。

## 链接导入

DIRECT_MEDIA_HOSTS 是精确 HTTPS 主机允许列表，空值关闭直链下载。每次 DNS 与重定向均检查公网地址，并固定连接 IP；不允许任意代理下载。站点元数据适配不绕过登录、付费或 DRM，yt-dlp 未启用。

## 运维

限制磁盘与 CPU/RAM，监控队列、租约、错误、磁盘、证书和备份。敏感 URL 与供应商内容不能写入公开日志。容器镜像分发前另行核查系统包、FFmpeg 构建、Redis 版本与 OCR 权重的许可要求，见 [许可说明](licensing.md)。
