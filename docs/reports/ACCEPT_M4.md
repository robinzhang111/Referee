# M4 阶段终验报告（ACCEPT_M4）

- **验收窗口**：`00 | 项目总控与工单调度`（独立复跑全量验证）
- **验收日期**：2026-12-14
- **验收范围**：`WO-013`（模型 Sidecar 契约统一与视觉控球调试叠画）、`WO-014`（片段原地微调重切与 ZIP 教学复盘包导出）、`WO-015`（3090 训练包打包/回传安装 CLI 与真实独立 `uvicorn` E2E 冒烟）
- **最终结论**：**✅ 全部通过（GO），Referee Review V2（M1–M4 共 20 项工单）全部工程开发与自动化验收圆满收官，正式进入真实比赛录像试用与实验室 RTX 3090 权重实测阶段**

---

## 1. 独立复验命令与实测结果

| 验证项 | 执行命令 | 实测结果 |
| :--- | :--- | :--- |
| 后端依赖完整性 | `backend\.venv\Scripts\python.exe -m pip check` | `No broken requirements found.`（exit 0） |
| 后端全量回归（M1–M4） | `backend\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider`（目录：`backend/`） | **435 passed, 167 subtests passed, 0 failed, 0 skipped**（122.47s，1 条既有 Starlette/httpx 弃用警告） |
| 前端 TypeScript 类型检查 | `npx.cmd --no-install tsc --noEmit`（目录：`frontend/`） | 零类型错误（exit 0） |
| 前端单元测试（Vitest） | `npm.cmd run test -- --no-cache --configLoader runner`（目录：`frontend/`） | **5 test files, 40 passed (40)**（8.66s，零失败、零跳过） |
| 前端生产构建（Vite） | `npm.cmd run build -- --configLoader runner`（目录：`frontend/`） | 1612 modules transformed，构建成功（3.60s），产物落盘 `frontend/dist/` |
| 真实独立进程 E2E 冒烟 | `backend\.venv\Scripts\python.exe -B scripts/e2e_smoke.py` | **status: passed（exit 0，14s）**：8/8 检查全绿（SPA 静态资源、健康/检测配置、建赛+自动上传出片、SSE 终态、Range 播放+缩略图、18+11 标签复盘、检索/统计/CSV、在线备份），`uvicorn_exit_code: 0`，`workspace_removed: true` |
| 新增 CLI 入口检查 | `sync_3090_bundle.py --help` & `preview_possession_overlay.py --help` | 退出码均为 0 |

---

## 2. 分工单验收核对表

| 工单 | 验收要点核查 | 交付报告 | 结论 |
|---|---|---|---|
| **WO-013** | 统一 `whistle_onnx.py`、`possession_onnx.py`、`ball_wasb_onnx.py` 的 sidecar `sha256` 校验与元信息兼容（原生兼容 `WO-012` 默认导出，明确区分 `[396]` / `[402]` / `[0]` 哨声槽位）；实现纯 NumPy + FFmpeg 的 `debug_overlay.py` 与 `scripts/preview_possession_overlay.py` 叠画回看工具。 | [WO_013_REPORT.md](WO_013_REPORT.md) | **PASS** |
| **WO-014** | `PATCH /api/clips/{clip_id}/recut` 支持原子重切 MP4 与缩略图且 100% 保留原 `clip_id`、复盘、标签与修订历史；`GET /api/export/package` 一键打包筛选后的 MP4 + UTF-8 BOM CSV + JSON + README 为 ZIP 教学包；前端 `ReviewDrawer` 重切面板与 `ReviewLibraryPage` ZIP 导出按钮、Mock 与 Vitest 全绿。 | [WO_014_REPORT.md](WO_014_REPORT.md) | **PASS** |
| **WO-015** | `scripts/sync_3090_bundle.py` 支持一键打包双 3090 训练包（保留纯 LF）及回传 `.onnx` + `.meta.json` 的 SHA-256 + ORT 校验与原子安装；`scripts/e2e_smoke.py` 启动真实独立 `uvicorn` 服务完成全链路冒烟并干净退出清理。 | [WO_015_REPORT.md](WO_015_REPORT.md) | **PASS** |

---

## 3. 工程收官状态与下一步实战清单

所有不依赖真实 3090 权重或用户真实录像的工程研发工作均已 **100% 完成并验收通过**。接下来仅剩真实实战动作：
1. **本机立即试用**：双击根目录 `start.cmd`，上传 1 段真实篮球录像体验「自动找哨 → 自动出片 → 微调重切 → 18+11 复盘 → 统计看板 → ZIP 教学包导出」。
2. **实验室 RTX 3090 导出真实模型**：运行 `sync_3090_bundle.py pack-training` 生成上传包，在 3090 上分别导出 `frame_mn10.onnx` / `ced_tiny.onnx`（哨声）与 `possession_det.onnx` / 可选 `wasb_ball.onnx`（进攻起点），回传后用 `sync_3090_bundle.py install-models` 一键校验安装至 `models/`。
3. **真实录像横评与按需微调**：用 `benchmark_whistle.py` 与 `benchmark_possession.py` 客观评估真实比赛效果；如有球鞋误报或特定场地适应问题，用 3090 工具包微调重导即可零改动热替换。
