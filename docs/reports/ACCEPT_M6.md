# M6 阶段整体验收报告（ACCEPT_M6）

- **验收窗口**：`00 | 项目总控与工单调度`（独立复跑全量验证）
- **验收日期**：2026-12-14
- **验收范围**：`WO-019`（终点识别协议 `ReportingEndDetector` + 离线/Pose 终点 + VLM 双向插件 + 局部时间窗秒级搜哨）、`WO-020`（Alembic 0002 `end_source` 迁移 + 默认切按需模式 + `/targeted-whistle-search` / `/refine-boundaries` API）、`WO-021`（「按记忆时间定向找片」批量输入面板 + 视频框选记录台 + 双向起止来源徽章与判定理由 + VLM 配置页）
- **最终结论**：**✅ 全部通过（GO），M1–M6 共 26 项工单全量自动化验收通过，正式进入实验室 RTX 3090 权重导出/微调与真实篮球录像联调阶段**

---

## 1. 独立复验命令与实测结果

| 验证项 | 执行命令 | 实测结果 |
| :--- | :--- | :--- |
| 后端依赖完整性 | `backend\.venv\Scripts\python.exe -m pip check` | `No broken requirements found.`（exit 0） |
| 后端全量回归（M1–M6） | `backend\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider`（目录：`backend/`） | **468 passed, 167 subtests passed, 0 failed, 0 skipped**（152.99s，1 条既有 Starlette/httpx 弃用警告） |
| 前端 TypeScript 类型检查 | `npx.cmd --no-install tsc --noEmit`（目录：`frontend/`） | 零类型错误（exit 0） |
| 前端单元测试（Vitest） | `npm.cmd run test -- --no-cache --configLoader runner`（目录：`frontend/`） | **7 test files, 51 passed (51)**（10.09s，零失败、零跳过） |
| 前端生产构建（Vite） | `npm.cmd run build -- --configLoader runner`（目录：`frontend/`） | 1619 modules transformed，构建成功（3.70s），产物落盘 `frontend/dist/` |
| 真实独立进程 E2E 冒烟 | `backend\.venv\Scripts\python.exe -B scripts/e2e_smoke.py` | **status: passed（exit 0，17s）**：8/8 检查全绿，`uvicorn_exit_code: 0`，`workspace_removed: true` |

---

## 2. 分工单验收核对表

| 工单 | 验收要点核查 | 交付报告 | 结论 |
|---|---|---|---|
| **WO-019** | `whistle_baseline` 与 `whistle_onnx` 支持 `search_windows` 局部 FFmpeg `-ss/-to` 秒级解码并还原绝对秒数；新增 `ReportingEndDetector` 协议与 `reporting_end` 注册类别（`fallback_end_window`、`video_reporting_end`、`onnx_reporting_end`）；新增按需 `vlm_boundary.py`（`vlm_possession_start` / `vlm_reporting_end` + 联合单次请求，OpenAI 兼容 Vision HTTP，严禁落盘 Key）。 | [WO_019_REPORT.md](WO_019_REPORT.md) | **PASS** |
| **WO-020** | Alembic `0002_add_end_source.py` 原地安全加列升级既有 `0001` 库；`pipeline-defaults` 默认切为按需模式（`auto_process_on_upload=false`, `post_roll_sec=8.0`, `targeted_window_radius_sec=90.0`, 含 `vlm_configured` 探测）；实现 `POST /api/media/{id}/targeted-whistle-search` 与 `POST /api/media/{id}/refine-boundaries`（仅对选中哨声跑双向定界与自动截片并推送 SSE，不误切未选哨声）。 | [WO_020_REPORT.md](WO_020_REPORT.md) | **PASS** |
| **WO-021** | 比赛详情页默认切按需模式；工作台新增 `TargetedSearch` 批量记忆时间/备注输入与局部搜哨试听、`TableZonePicker` 画面框选记录台归一化区域、`BoundaryEvidence` 双向起点/终点来源徽章与中文判定依据、`MaintenancePage` VLM 端点配置与就绪指示灯，Mock 与 51 项 Vitest 全绿。 | [WO_021_REPORT.md](WO_021_REPORT.md) | **PASS** |
