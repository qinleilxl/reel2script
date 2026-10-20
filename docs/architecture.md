# 架构

```text
Browser → Caddy → FastAPI → PostgreSQL
   │                 │         ↑
   └── private R2    └── Outbox → Scheduler → Redis → Celery Worker
                            Worker → FFmpeg / RapidOCR / Qwen Omni / R2
```

React 负责导入、阅读、视频同步和当前稿编辑；FastAPI 是唯一业务后端。浏览器通过受限签名 URL 直接上传/播放私有 R2 内容，视频不经过普通 API 请求体。

PostgreSQL 保存账户、项目、剧集、当前稿、角色、任务、观察证据和导出信息。Alembic 保留历史迁移；旧快照只用于兼容。写入以 owner、CSRF、Origin、幂等键与 revision 共同约束。

任务和 Outbox 同事务创建。Scheduler 补投，Worker 持有可续租租约；发布前再次校验 owner、项目、剧集与租约。重试复用输入哈希匹配的阶段结果；在未拿到响应的供应商请求处仍可能发生重复计费，不承诺 exactly-once。

默认生成使用字幕工作流：Omni 输出完整说话轮次及可观察行为，RapidOCR 并行提供烧录字幕观察，映射补时间。未校准 OCR 不直接覆盖整轮文字；用字分歧由用户明确采用。跨集上下文按 owner/project 隔离并在执行前冻结。

CurrentScript 原位保存，revision 冲突返回 409。重新生成成功直接替换当前稿。流式预览独立存储，未完成 JSON 不能编辑或导出；SSE 重连只读快照，不触发新模型调用。

删除立即令对象 API 不可访问，后台清理 R2 与相关记录；备份需按部署者制定的保留期独立处理。项目不启用通用 yt-dlp 下载、自动审核、独立 ASR/VAD 或第二视觉。
