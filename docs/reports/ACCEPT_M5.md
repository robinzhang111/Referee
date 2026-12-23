# M5 阶段整体验收报告（ACCEPT_M5）

- **验收窗口**：`00 | 项目总控与工单调度`（独立复跑全量验证）
- **验收日期**：2026-12-14
- **验收范围**：`WO-016`（无 GPU 本机算法原地兼容升级）、`WO-017`（Windows NumPy 主线程预热 + 批量复盘/删除 API + 系统维护中心后端）、`WO-018`（专业裁判录像播放器 + 记录表灯箱缩放 + 复盘库批量工具栏 + 系统维护页前端）
- **最终结论**：**✅ 全部通过（GO），M1–M5 共 23 项工单全部开发并验收通过**

---

## 1. 独立复验命令与实测结果

| 验证项 | 执行命令 | 实测结果 |
| :--- | :--- | :--- |
| 后端依赖完整性 | `backend\.venv\Scripts\python.exe -m pip check` | `No broken requirements found.`（exit 0） |
| 后端全量回归（M1–M5） | `backend\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider`（目录：`backend/`） | **451 passed, 167 subtests passed, 0 failed, 0 skipped**（137.79s，1 条既有 Starlette/httpx 弃用警告） |
| 前端 TypeScript 类型检查 | `npx.cmd --no-install tsc --noEmit`（目录：`frontend/`） | 零类型错误（exit 0） |
| 前端单元测试（Vitest） | `npm.cmd run test -- --no-cache --configLoader runner`（目录：`frontend/`） | **6 test files, 45 passed (45)**（8.68s，零失败、零跳过） |
| 前端生产构建（Vite） | `npm.cmd run build -- --configLoader runner`（目录：`frontend/`） | 1616 modules transformed，构建成功（4.01s），产物落盘 `frontend/dist/` |
| 真实独立进程 E2E 冒烟 | `backend\.venv\Scripts\python.exe -B scripts/e2e_smoke.py` | **status: passed（exit 0，15s）**：8/8 检查全绿，`uvicorn_exit_code: 0`，`workspace_removed: true` |

---

## 2. 分工单验收与跨模块契约核对

| 工单 | 验收要点核查 | 交付报告 | 结论 |
|---|---|---|---|
| **WO-016** | `baseline_narrowband` 增加纯音度/频谱集中度、峰频连续性抗球鞋跳频与滑动自适应噪底（低音量 0.009 幅值仍稳检，白噪声欢呼与随机跳频 0 误报）；`video_motion_start` 新增短黑白淡入淡出切分与左右三区半场运动重心转移检测（双向快攻均命中），无拐点继续诚实降级 `fallback`，全部既有版本与参数兼容。 | [WO_016_REPORT.md](WO_016_REPORT.md) | **PASS** |
| **WO-017** | `main.py` 主线程预热 NumPy 根除 Windows 线程加载卡顿；实现 `POST /api/reviews/batch`、`POST /api/clips/batch-delete`、`GET /api/system/storage-summary`、`POST /api/system/backup-full`、`GET /api/system/orphans`、`POST /api/system/orphans/clean`、`GET /api/system/models`、`POST /api/system/models/upload`（真实 ORT 校验 + 原子发布回滚）与 `POST /api/system/legacy-import`（只读 dry-run + 幂等导入）。 | [WO_017_REPORT.md](WO_017_REPORT.md) | **PASS** |
| **WO-018** | `ProVideoPlayer`（0.25x–2x 倍速、`,`/`. ` 按真实 FPS 逐帧步进、`L` 键 A-B 循环播放）、`ScoresheetLightbox`（记录表大图弹窗滚轮缩放与拖拽平移）、`ReviewBatchToolbar`（多选批量改状态、追加标签、批量删除二次确认）、`MaintenancePage`（存储统计、完整备份、孤儿体检预览/清理、模型槽位上传、旧库预演/导入）与 Mock 同步全绿。 | [WO_018_REPORT.md](WO_018_REPORT.md) | **PASS** |

- **前后端跨窗口契约实查**：核对 `backend/app/services/maintenance_service.py` 与 `WO-018` 前端客户端，`GET /api/system/models` 返回 `{models_dir, items: [{slot, installed, size_bytes, has_meta, sha256}]}`，以及批量复盘/删除、孤儿体检、完整备份与旧库导入的路径与字段**逐项 100% 一致**。
