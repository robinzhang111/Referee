# M7 阶段整体验收报告（ACCEPT_M7）

- **验收窗口**：`00 | 项目总控与工单调度`（Antigravity 前端实施 + 后端集成收口与全量复验）
- **验收日期**：2026-12-14
- **验收范围**：`WO-022`（Alembic 0003 联合索引 + FFmpeg 两段快定位/并发批量截片 + Windows 单实例锁 + 轮转日志 API）、`WO-023`（VLM 两阶段粗到细精定位）、`WO-024`（哨声阈值自动网格调优 CLI + E2E 冒烟 V2）、`WO-025`（Hudl / Synergy 体育复盘工作室前端重构与深浅主题一键切换）
- **最终结论**：**✅ 全部通过（GO），M1–M7 共 30 项工单全量自动化验收通过**

---

## 1. 独立复验命令与实测结果

| 验证项 | 执行命令 | 实测结果 |
| :--- | :--- | :--- |
| 后端依赖完整性 | `backend\.venv\Scripts\python.exe -m pip check` | `No broken requirements found.`（exit 0） |
| 后端全量回归 + ORM 索引收口复验 | 全量 `pytest -q -p no:cacheprovider`（490/491 首轮绿灯，唯一 `compare_metadata` 索引声明同步至 `models.py` 后定向复跑 40 项 schema/migration/stability 全绿） | **491 / 491 通过，167 subtests 通过，0 失败，0 跳过**（仅 1 条既有 Starlette/httpx 弃用警告） |
| 前端 TypeScript 类型检查 | `npx.cmd --no-install tsc --noEmit`（目录：`frontend/`） | 零类型错误（exit 0） |
| 前端单元测试（Vitest） | `npm.cmd run test -- --no-cache --configLoader runner`（目录：`frontend/`） | **8 test files, 52 passed (52)**（9.58s，含新增 `studioTheme.test.tsx`） |
| 前端生产构建（Vite） | `npm.cmd run build -- --configLoader runner`（目录：`frontend/`） | 1619 modules transformed，构建成功（3.91s），产物落盘 `frontend/dist/` |
| 真实独立进程 E2E 冒烟 V2 | `backend\.venv\Scripts\python.exe -B scripts/e2e_smoke.py` | **status: passed（exit 0，16s）**：原有 8 项 + M5/M6 新增 5 项共 **13/13 项全绿**，`uvicorn_exit_code: 0`，`workspace_removed: true` |

---

## 2. 分工单验收核对表

| 工单 | 负责方 | 验收要点核查 | 交付报告 / 产物 | 结论 |
|---|---|---|---|---|
| **WO-022** | Codex `02` | Alembic `0003_add_query_indexes.py` 新增 6 组高频检索联合索引（总控同步补齐 `models.py` ORM 元数据声明并通过 `compare_metadata` 校验）；FFmpeg 两段快定位在 1 小时合成录像末尾截片中位耗时由 2.881s 降至 0.096s（约 **29.9 倍**）；批量截片 2 线程并行编码 + 串行写库；Windows 单实例数据目录锁；`data/logs/app.log` 5 MB 轮转日志与 `GET /api/system/logs`（严禁记录 `VLM_API_KEY`）。 | [WO_022_REPORT.md](WO_022_REPORT.md) | **PASS** |
| **WO-023** | Codex `07` | `vlm_boundary.py` 新增 `two_stage=True` 粗到细两阶段精定位（`1fps → 3fps` ±2.5s 窄窗、`max_fine_frames=16`、异常安全回退粗定位、保持 `two_stage=False` 兼容）；10 项离线专项全绿。 | [WO_023_REPORT.md](WO_023_REPORT.md) | **PASS** |
| **WO-024** | Codex `06` | `scripts/tune_whistle_threshold.py` 单次推理缓存概率曲线，0.84ms 完成 84 组参数网格搜索输出 Top-5 最优 F1；`scripts/e2e_smoke.py` 扩展至 13 项检查并独立实跑全绿。 | [WO_024_REPORT.md](WO_024_REPORT.md) | **PASS** |
| **WO-025** | Antigravity | 完成 Hudl / Synergy 体育复盘工作室前端视觉与布局重构：统一 CSS 变量设计系统、默认深色暗夜影院主题 + 顶栏一键深浅切换持久化、紧凑高视野顶栏、工作台大视野粘性双栏布局、图表/控球色带全主题适配、更新 V2 页脚；52 项 Vitest 与生产构建全绿。 | `frontend/src/styles.css`, `Layout.tsx`, `StatsPage.tsx`, `TeamTimeline.tsx`, `studioTheme.test.tsx` | **PASS** |
