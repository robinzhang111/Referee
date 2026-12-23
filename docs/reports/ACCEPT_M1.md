# M1 前后端联调与整体验收报告（ACCEPT_M1）

- **验收窗口**：`03 | 前后端联调与M1整体验收`
- **验收日期**：2026-12-18
- **输入依据**：
  - [ACCEPT_WAVE1.md](ACCEPT_WAVE1.md)（M1 第 1 波次整体验收通过）
  - [ACCEPT_WAVE2.md](ACCEPT_WAVE2.md)（M1 第 2 波次整体验收及媒体存储改造补充验收通过）
  - [WO_MEDIA_STORAGE_REPORT.md](WO_MEDIA_STORAGE_REPORT.md)（媒体存储与文件命名改造交付报告）
  - [start.cmd](../../start.cmd)（Windows 一键启动脚本）
- **最终结论**：**✅ 自动化与真实独立服务联调全部通过（GO），已具备真实篮球录像人工试用与 M1 冻结条件**

---

## 1. 独立复验命令与实测结果

本窗口在 `D:\My_project\裁判员数据库\referee-review-v2` 对当前代码与构建产物执行了独立全量复验：

| 验证项 | 执行命令 | 实测结果 |
| :--- | :--- | :--- |
| 后端依赖完整性 | `backend\.venv\Scripts\python.exe -m pip check` | `No broken requirements found.`（exit 0） |
| 后端全量测试 | `backend\.venv\Scripts\python.exe -B -m pytest tests --basetemp .pytest_cache/m1-accept -q`（`PYTHONPATH=backend`、`PYTHONUTF8=1`） | **513 passed, 1 warning, 167 subtests passed in 151.96s**（零失败、零跳过） |
| 前端 TypeScript 类型检查 | `npx tsc --noEmit`（目录：`frontend/`） | 零类型错误（exit 0） |
| 前端单元测试（Vitest） | `npm run test`（目录：`frontend/`） | **Test Files 9 passed (9), Tests 56 passed (56) in 8.69s**（零失败、零跳过） |
| 前端生产构建（Vite） | `npm run build`（目录：`frontend/`） | `1620 modules transformed`，构建成功（`3.34s`），产物落盘 `frontend/dist/` |
| `start.cmd` 内联 PowerShell 语法校验 | `[System.Management.Automation.Language.Parser]::ParseInput(...)` | `PS1 errors: 0, PS2 errors: 0`（exit 0） |
| 单实例锁模块检查 | `backend\.venv\Scripts\python.exe -B -m app.db.instance_lock`（目录：`backend/`） | 正常退出（exit 0） |
| 真实独立 `uvicorn` 全链路 E2E 冒烟 | `backend\.venv\Scripts\python.exe -B scripts/e2e_smoke.py` | **13/13 项全部通过**（`status: "passed"`、`uvicorn_exit_code: 0`、`workspace_removed: true`） |

> **说明**：全量 `pytest` 唯一告警为既有 `StarletteDeprecationWarning`（`fastapi/testclient.py` 提示 `httpx` 弃用），零功能影响。

---

## 2. 联调与验收要点核查

### 2.1 前后端静态托管与 E2E 联调闭环
通过 `scripts/e2e_smoke.py` 启动真实独立 `uvicorn` 进程（挂载最新 `frontend/dist/`），完成以下 13 项端到端验证：
- **基础与托管（8 项）**：`spa_and_assets`、`health_detectors_and_defaults`、`match_and_auto_upload`、`analysis_and_clip_sse`、`range_and_thumbnail`、`review_and_builtin_tags`、`search_stats_and_csv`、`backup`。
- **增强与媒体存储闭环（5 项）**：`targeted_whistle_search`、`refine_boundaries_and_clip`、`clip_recut_preserve_review`、`batch_review_and_zip_package`、`maintenance_endpoints`。

### 2.2 媒体存储与文件命名改造衔接（`WO_MEDIA_STORAGE_REPORT.md`）
- [config.py](../../backend/app/config.py) 默认媒体根目录指向 `比赛数据/`（支持 `FILES_DIR` 覆盖，测试隔离回退 `<data_dir>/files`），[main.py](../../backend/app/main.py) 启动时自动初始化 `导出文件/` 目录与单实例锁 `instance_lock`。
- [match_service.py](../../backend/app/services/match_service.py)、[clip_service.py](../../backend/app/services/clip_service.py)、[clips.py](../../backend/app/api/clips.py) 已完成 `storage_folder` 分配、原位重切原子替换与 `?v={sha256}` 缓存刷新、中文文件名下载及历史 `data/files` 回退读取/备份，并随 513 项后端测试与 E2E 冒烟全量通过。

### 2.3 `start.cmd` 一键启动链路核查
- [start.cmd](../../start.cmd) 固定使用 `backend\.venv\Scripts\python.exe` 并校验 `sys.version_info >= (3, 11)`。
- 先执行 `python -B -m app.db.instance_lock` 防止同数据目录多开冲突。
- 通过内联 PowerShell `TcpListener` 从 `8000` 起探测空闲回环端口，后台轮询 `/api/health` 就绪后自动打开默认浏览器，前台阻塞运行 `uvicorn app.main:app --host 127.0.0.1 --port %REVIEW_PORT%`。

### 2.4 快捷键与交互体验（自动化覆盖 + 人工实操待确认）
- 前端 `wave2.test.tsx` 与 `uxPolishAndAnnotator.test.tsx` 等 56 项 Vitest 单测已覆盖 `Space`（播放/暂停）、`1–4`（判罚设置）、`Ctrl+S`（保存）、`J/↓` 与 `K/↑`（检索列表切换）、`I/O`（入点/出点）、文本输入隔离及保存并下一条等交互契约。
- **待人工实操确认项**：当前仓库 `比赛数据/` 尚未放入真实篮球录像，`start.cmd` 双击拉起浏览器后使用真实长录像完成「建档 → 标哨/搜哨 → 截片 → 快捷键复盘 → 检索导出」的人工体感试用，由用户在本地桌面双击 `start.cmd` 完成即可正式冻结 M1。
