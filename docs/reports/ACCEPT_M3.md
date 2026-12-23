# M3 阶段整体验收报告（ACCEPT_M3）

- **验收窗口**：`00 | 项目总控与工单调度`（独立复跑全量验证）
- **验收日期**：2026-12-14
- **验收范围**：`WO-010`（同队完整进攻起点视觉引擎）、`WO-011`（「上传即自动出片」全自动流水线与控球证据色带）、`WO-012`（实验室 RTX 3090 篮球视觉导出/微调工具包与进攻起点横评 CLI）
- **最终结论**：**✅ 全部通过（GO），准予放行进入 M4 工程收口与实战增强**

---

## 1. 独立复验命令与实测结果

| 验证项 | 执行命令 | 实测结果 |
| :--- | :--- | :--- |
| 后端依赖完整性 | `backend\.venv\Scripts\python.exe -m pip check` | `No broken requirements found.`（exit 0） |
| 后端全量回归（含 M1/M2/M3） | `backend\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider`（目录：`backend/`） | **417 passed, 167 subtests passed, 0 failed, 0 skipped**（103.19s，1 条既有 Starlette/httpx 弃用警告） |
| 前端 TypeScript 类型检查 | `npx.cmd --no-install tsc --noEmit`（目录：`frontend/`） | 零类型错误（exit 0） |
| 前端单元测试（Vitest） | `npm.cmd run test -- --no-cache --configLoader runner`（目录：`frontend/`） | **4 test files, 37 passed (37)**（8.20s，零失败、零跳过） |
| 前端生产构建（Vite） | `npm.cmd run build -- --configLoader runner`（目录：`frontend/`） | 1611 modules transformed，构建成功（3.29s），产物落盘 `frontend/dist/` |
| 进攻起点横评 CLI | `backend\.venv\Scripts\python.exe -B scripts/benchmark_possession.py --help` | 正常输出全部参数（exit 0） |
| 3090 视觉脚本换行核查 | 逐字节核查 `training/possession_3090/*.sh` | `run_export_vision.sh` (585B) / `run_finetune_vision.sh` (178B) 均 **纯 LF、NO_BOM** |

---

## 2. 分工单验收核对表

| 工单 | 验收要点核查 | 交付报告 | 结论 |
|---|---|---|---|
| **WO-010** | 纯 NumPy ByteTrack 双阶段 IoU 追踪、躯干 LAB 球衣分队与裁判排除、可选 WASB 3 帧热图小球双路融合、同队传球不断链球权状态机（含换权/硬切/死球/篮筐边界与 `evidence.team_timeline`），保留既有注册名与旧纯函数兼容；真实 ONNX Runtime 微型图与合成测试全绿。 | [WO_010_REPORT.md](WO_010_REPORT.md) | **PASS** |
| **WO-011** | `GET/PUT /api/system/pipeline-defaults` 持久化与 `"auto"` 智能权重探测；`POST /api/matches/{id}/media/upload` 支持 `auto_process` + `auto_clip` 一键串联找哨→找起点→自动截片与缩略图（向后兼容旧调用）；SSE 增量阶段进度；前端比赛详情页默认自动出片开关/进度卡片与工作台 `TeamTimeline` 控球色带全绿。 | [WO_011_REPORT.md](WO_011_REPORT.md) | **PASS** |
| **WO-012** | `training/possession_3090/` 完成比赛级防泄漏切分、YOLO 4 类（`ball/player/referee/rim`）内置 NMS 导出与可选 WASB 导出及微调脚本（纯 LF）；`scripts/benchmark_possession.py` 完成 CSV/JSON 标注横评与 AI 子集/全量误差统计。 | [WO_012_REPORT.md](WO_012_REPORT.md) | **PASS** |

---

## 3. 跨模块核查发现的小接缝（已转入 M4 `WO-013` 统一消除）

1. **`possession_det.meta.json` 的 `sha256` 字段兼容性**：`WO-012` 导出脚本默认在 sidecar 写入 `sha256`，而 `WO-010` 的 `possession_onnx.py` 加载器目前拒绝未知键 `sha256`（需传 `--wo010-sidecar` 绕过）。纳入 `WO-013` 统一让加载器原生接受并校验可选 `sha256`，彻底消除回传 3090 权重时的手工参数陷阱。
2. **AudioSet `402` vs `396` 明确保护**：同步纳入 `WO-013` 在 `whistle_onnx.py` 增加清晰的 `class_mapping_note` / `sha256` 校验与诊断日志。
