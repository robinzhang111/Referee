# M2 阶段验收报告（性价比模型选型与统计看板）

> **验收窗口**：`04 | 性价比模型选型与M2验收`
> **验收日期**：2026-12-14
> **验收范围**：`WO-006`（ONNX 哨声插件）、`WO-007`（进攻起点视频/ONNX 插件）、`WO-008`（裁判统计看板）、`WO-009`（实验室 RTX 3090 导出与微调工具包）
> **验收结论**：**代码与离线自动化验收通过（有条件放行，待实验室 RTX 3090 实测导出/微调与真实录像横评后冻结 M2）**

---

## 一、实测验证命令与结果

| 检查项 | 执行目录与命令 | 结果 |
|---|---|---|
| 后端全量回归 | `backend/`: `.\.venv\Scripts\python.exe -B -m pytest -q` | **394 passed, 167 subtests passed, 0 failed, 0 skipped**（90.56s，1 条既有 Starlette/httpx 弃用警告） |
| 前端类型检查 | `frontend/`: `npx.cmd --no-install tsc --noEmit` | **退出码 0**（零类型错误） |
| 前端 Vitest 回归 | `frontend/`: `npm.cmd run test -- --no-cache --configLoader runner` | **3 个测试文件、34 项全部通过**（5.64s，含 `stats.test.tsx` 4 项） |
| 前端构建产物 | 检查 `frontend/dist/index.html` | **存在**（`True`） |
| ONNX 预设检查 | 根目录: `backend/.venv/Scripts/python.exe -B scripts/prepare_whistle_onnx.py verify-presets` | **退出码 0**（`frame_mn10.onnx`、`ced_tiny.onnx` 当前为 `MISSING`） |
| 3090 Bash 脚本换行 | 逐字节检查 `training/whistle_3090/*.sh` | **纯 LF，无 CR、无 BOM**（`run_export_pretrained.sh`: 833B；`run_finetune.sh`: 843B；含 `.gitattributes`） |

---

## 二、重点专项核对

### 1. AudioSet Whistle 类别索引（402 vs 396）在 WO-006 与 WO-009 之间的口径一致性

- **现状核对**：
  - `WO-006`（`backend/app/detectors/whistle_onnx.py`、`scripts/prepare_whistle_onnx.py`）将 `OnnxModelSpec.target_class_indices` 默认设为 `[396]`。
  - `WO-009`（`training/whistle_3090/export_onnx.py`、`training/whistle_3090/README.md`、`docs/reports/WO_009_REPORT.md`）核实官方 AudioSet `class_labels_indices.csv` 与 CED-Tiny 中 `Whistle` 实际为 **402**、**396** 为 `Siren`。
  - `WO-009` 在 `export_onnx.py` 的 `class_mapping()` 中显式交换发布输出的 **396（`WHISTLE_SLOT`）与 402 槽位**，并在预训练导出 `.meta.json` 写入 `target_class_indices: [396]`；单 logit 微调导出写入 `target_class_indices: [0]`。
- **口径结论**：
  - 使用 `WO-009` 工具包导出的零样本 ONNX 与 `WO-006` 默认 `[396]` **完全兼容且口径一致**。
  - **风险提示**：若后续引入未经 `WO-009` 槽位互换的外部 AudioSet/CED 导出模型，切勿沿用默认 `[396]`（否则将读取 `Siren`），须在 `.meta.json` 或参数中显式指定 `[402]`；微调单 logit 模型在调用 `scripts/benchmark_whistle.py` 或 `scripts/onnx_whistle_worker.py` 时，须按 `WO-009` 文档显式传入 `target_class_indices: [0]` 以覆盖预设默认值。

### 2. ONNX 与视频起点插件回归（WO-006 / WO-007）

- `backend/app/detectors/registry.py` 已正确注册全部 6 个检测器：`baseline_narrowband`、`fallback_window`、`onnx_frame_mn10`、`onnx_ced_tiny`、`video_motion_start`、`onnx_possession_start`。
- `onnxruntime`、`numpy` 与权重均保持按需加载，在真实权重缺失（`MISSING`）状态下不影响应用启动与 `/api/detectors` 查询。
- 合成 ONNX 图与 FFmpeg 合成 MP4 测试均随全量 `pytest` 通过（394 passed）。

### 3. 统计看板前后端联调（WO-008）

- 后端 `backend/app/api/router.py` 已挂载 `backend/app/api/stats.py`（`GET /api/stats/overview` 与 `GET /api/stats/referees/{referee_id}`）。
- 前端 `StatsPage.tsx`、路由与顶栏入口通过 `tsc --noEmit` 与 Vitest（`stats.test.tsx` 含看板渲染、SVG 趋势、赛制筛选同步、裁判切换、标签联动筛选与清除）全部通过，且 `frontend/dist/` 已同步构建。

### 4. 实验室 RTX 3090 工具包与脚本规范（WO-009）

- `training/whistle_3090/run_export_pretrained.sh` 与 `run_finetune.sh` 均已逐字节确认为纯 LF 换行、无 CR/BOM，并配置了目录级 `.gitattributes`，可直接复制到 Linux 环境执行。

---

## 三、待办阻塞项（M2 最终冻结前提）

1. **实验室 RTX 3090 导出与微调**：在实验室 Linux RTX 3090 上运行 `training/whistle_3090/` 完成官方 `frame_mn10` / `ced_tiny` 导出及篮球域微调，将产出 `.onnx` + `.meta.json` 回传至本机 `models/`。
2. **真实录像三方横评与选型**：在本机使用真实篮球比赛录像与人工标注运行 `scripts/benchmark_whistle.py`，对比 `baseline_narrowband`、`onnx_frame_mn10`、`onnx_ced_tiny` 的事件级准确率与 CPU 耗时，选定默认高性价比模型。
3. **浏览器端到端人工走查**：启动服务后在浏览器中实测统计看板真实数据展示与 M2 模型热插拔截片流程。
