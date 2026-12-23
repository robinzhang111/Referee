# M1 第 2 波次整体验收报告（ACCEPT_WAVE2）

- **验收窗口**：`02 | 后端合拢与复盘检索验收`
- **验收日期**：2026-12-14
- **验收范围**：`WO-002B`、`WO-003B`、`WO-004`、`WO-005B`、`WO-006A`
- **最终结论**：**✅ 全部通过（GO），后端合拢与复盘检索波次验收通过，准予进入 `03 | 前后端联调与M1整体验收`**

---

## 1. 独立复验命令与实测结果

本验收窗口未直接采信子报告结论，而是在 `D:\My_project\裁判员数据库\referee-review-v2` 独立复跑了全量后端测试、脚本 CLI、前端检查/构建与静态托管验证：

| 验证项 | 执行命令 | 实测结果 |
| :--- | :--- | :--- |
| 后端依赖完整性 | `backend\.venv\Scripts\python.exe -m pip check` | `No broken requirements found.`（exit 0） |
| 后端全量测试（含波次 1/2 及已合入测试） | `backend\.venv\Scripts\python.exe -B -m pytest -v`（目录：`backend/`） | **394 passed, 1 warning, 167 subtests passed in 93.91s**（零失败、零跳过） |
| 哨声基准 CLI 入口 | `backend\.venv\Scripts\python.exe -B scripts/benchmark_whistle.py --help` | 正常输出全部约定参数（exit 0） |
| 前端 TypeScript 类型检查 | `npx tsc --noEmit`（目录：`frontend/`） | 零类型错误（exit 0） |
| 前端单元测试（Vitest） | `npm run test`（目录：`frontend/`） | **3 test files, 34 passed (34) in 7.01s**（零失败、零跳过） |
| 前端生产构建（Vite） | `npm run build`（目录：`frontend/`） | 1609 modules transformed，构建成功（2.79s），产物落盘 `frontend/dist/` |
| `start.cmd` 嵌入式 PowerShell 语法校验 | `[System.Management.Automation.Language.Parser]::ParseInput(...)` | `PS1 errors: 0, PS2 errors: 0`（exit 0） |
| 静态托管与 SPA 回退实测 | `create_app(Settings(data_dir=tmp))` + `TestClient`（含 `lifespan`） | `GET /` 200 HTML、`GET /matches/123` 200 SPA 回退、`GET /api/health` 200 `db_ready: True`、`GET /api/nonexistent` 404、`POST /matches` 405 |

> **说明**：全量 `pytest` 唯一告警仍为既有 `StarletteDeprecationWarning`（`fastapi/testclient.py` 提示 `httpx` 弃用），零功能影响。测试结束后核验 `data/` 与 `backend/data/` 均未生成测试脏目录。

---

## 2. 分工单验收核对表

| 工单 | 验收要点核查 | 交付报告 | 结论 |
| :--- | :--- | :--- | :---: |
| **WO-002B** | 补充 `python-multipart` 依赖；实现流式上传、SHA-256 同场去重、单记录表自动替换、FFprobe 探针、音频波形峰值 JSON、单区间 HTTP Range（200/206/416）、中文附件下载与比赛/素材级联文件清理；`test_media_api.py` 随全量通过。 | [WO_002B_REPORT.md](WO_002B_REPORT.md) | **PASS** |
| **WO-003B** | 进程内 `BackgroundTaskRunner` 线程池与退出排空；分析任务与分 run 事件隔离、SSE 多订阅实时广播与终态立即关闭（含旧 `queued` 状态过滤）、人工标哨/微调保留原证据、单条与批量 FFmpeg 精确截片及中点 JPEG 缩略图、Range 播放与失败回滚清理；`test_analysis_and_clips_api.py` 随全量通过。 | [WO_003B_REPORT.md](WO_003B_REPORT.md) | **PASS** |
| **WO-004** | 复盘保存与 `review_revisions` 版本快照留痕、跨场多维筛选检索、JSON/CSV（UTF-8 BOM 13 列）导出；`ClipWithReviewOut` / `ClipSearchItem` 契约冻结；`main.py` 接入 `frontend/dist` 静态托管与 SPA 回退（排除 `/api` 与越界路径）；根目录新增 `start.cmd`；`test_reviews_search_export_api.py` 随全量通过。 | [WO_004_REPORT.md](WO_004_REPORT.md) | **PASS** |
| **WO-005B** | `frontend/src/types/api.ts` 与 `api/index.ts` 对齐波次 2 媒体 URL、404 默认空复盘及 SSE 终态清理；`ReviewDrawer` / `ReviewShortcuts` 实现 Space/1–4/Ctrl+S 快捷键与输入隔离；`ReviewLibraryPage` 支持 J/↓、K/↑ 导航；`WorkbenchPage` 增加 4 类候选筛选、全选待处理与片段缩略图预览；`wave2.test.tsx` 16 项及全量 34 项前端单测、构建通过。 | [WO_005B_REPORT.md](WO_005B_REPORT.md) | **PASS** |
| **WO-006A** | 纯标准库 + 既有插件/探针实现 `scripts/benchmark_whistle.py` 多模型哨声评测 CLI（支持 JSON/CSV 标注、内置与 `--subprocess-cmd` 外部检测器、P/R/F1、FP/h、时间误差与 RTF 输出）；`test_benchmark_whistle.py` 随全量通过且 `--help` 正常。 | [WO_006A_REPORT.md](WO_006A_REPORT.md) | **PASS** |

---

## 3. `start.cmd` 与静态托管专项核查

1. **`start.cmd` 启动链路核查**：
   - 固定绑定 `backend\.venv\Scripts\python.exe`，并强制校验 `sys.version_info >= (3, 11)`，避免误用系统全局旧 Python。
   - 通过 PowerShell `TcpListener` 从 `8000` 顺延探测可用回环端口，后台轮询 `http://127.0.0.1:%REVIEW_PORT%/api/health`（`status == 'ok'`）后自动拉起默认浏览器，前台阻塞运行 `uvicorn app.main:app --host 127.0.0.1 --port %REVIEW_PORT%`。
   - 两段内联 PowerShell 经原生语法解析器检查均零语法错误。
2. **静态托管与路由边界核查（`backend/app/main.py`）**：
   - 存在 `frontend/dist/index.html` 时自动挂载 `/assets` 并注册静态与 SPA 回退路由；已确认 `frontend/dist/` 包含最新构建产物（`index.html`、`assets/index-Bu8tZKzZ.css`、`assets/index-BxlSR3CP.js`、`court.svg`、`mock-court.mp4`）。
   - `/api` 与 `/api/*` 显式返回 JSON `404`，非 `GET`/`HEAD` 请求返回 `405`，并校验 `target.is_relative_to(frontend_dist)` 防止路径穿越。

---

## 4. 遗留边界与后续窗口注意事项

1. **真实硬件与人工交互体验留待 M1 收尾窗口**：本次验收覆盖了全量自动化后端（含真实 FFmpeg 合成媒体）、前端单测/构建、静态托管与脚本静态检查；`start.cmd` 双击拉起浏览器与真实篮球长录像的端到端人工复盘体验，交由 `03 | 前后端联调与M1整体验收` 完成。
2. **M2 工单进展提示**：复跑全量 `pytest` 时已观测到仓库中存在 `WO-006` / `WO-008` / `WO-009` 相关测试（均已一并通过），其专项模型选型与 M2 整体验收仍按 `WINDOW_CHECKLIST.md` 由 `04 | 性价比模型选型与M2验收` 窗口负责。

---

## 5. 补充验收：媒体存储与文件命名改造（2026-12-18）

依据 [WO_MEDIA_STORAGE_REPORT.md](WO_MEDIA_STORAGE_REPORT.md) 进行独立复验与代码核查，**全部通过（PASS）**：

| 验收项 | 核查与实测结果 | 结论 |
| :--- | :--- | :---: |
| **Alembic `0005` 迁移往返** | 在隔离临时库执行 `upgrade 0004` → `upgrade head` → `downgrade 0004` → `upgrade head` → `current`，退出码 0，最终版本 `0005 (head)`。 | **PASS** |
| **全量后端测试** | `backend\.venv\Scripts\python.exe -B -m pytest tests --basetemp .pytest_cache/storage-verify -q`（`PYTHONPATH=backend`、`PYTHONUTF8=1`）：**513 passed, 1 warning, 167 subtests passed in 167.24s**（零失败、零跳过）。 | **PASS** |
| **比赛存储路径与命名** | [config.py](file:///D:/My_project/裁判员数据库/referee-review-v2/backend/app/config.py) 默认媒体根为 `比赛数据/`（支持 `FILES_DIR` 覆盖，测试隔离时回退 `<data_dir>/files`）；[match_service.py](file:///D:/My_project/裁判员数据库/referee-review-v2/backend/app/services/match_service.py) 创建比赛分配 `storage_folder`，已有素材时更新比赛信息保留原目录与文件名。 | **PASS** |
| **中文片段下载** | [clips.py](file:///D:/My_project/裁判员数据库/referee-review-v2/backend/app/api/clips.py) 新增 `GET /api/clips/{clip_id}/download`，通过 `FileResponse(..., filename=PurePosixPath(clip.relative_path).name)` 以 UTF-8 文件名返回下载。 | **PASS** |
| **重切与缓存刷新** | [clip_service.py](file:///D:/My_project/裁判员数据库/referee-review-v2/backend/app/services/clip_service.py) `recut_clip` 保留原 `relative_path`，经 `TemporaryDirectory` + `replace_files` 原子替换视频与缩略图并在失败时回滚；`output()` 输出的 `stream_url` 与 `thumbnail_url` 均附带 `?v={clip.sha256}`。 | **PASS** |
| **历史素材读取与备份** | [storage.py](file:///D:/My_project/裁判员数据库/referee-review-v2/backend/app/media/storage.py) `resolve_stored_path` 与 [backup.py](file:///D:/My_project/裁判员数据库/referee-review-v2/backend/app/db/backup.py) `backup_full` 支持回退读取并备份 `data/files` 中的历史 `matches/`、`clips/`、`exports/` 素材。 | **PASS** |

