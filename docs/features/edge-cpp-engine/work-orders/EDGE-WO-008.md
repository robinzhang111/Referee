# EDGE-WO-008：只读 SQLite 标注导出、真实比赛音轨 INT8 重校准与 Recall-FA/h 实测基准

- **所属分支**：`feat/edge-cpp-engine`
- **承接窗口**：Codex `EDGE-05 | Phase4真实比赛基准与INT8重校准`（与 `EDGE-04` 并行）
- **独占写边界**：
  - `edge/python_eval/export_sqlite_gt.py`
  - `edge/python_eval/real_match_benchmark.py`
  - `edge/python_eval/tests/test_sqlite_and_real_bench.py`
  - `docs/features/edge-cpp-engine/reports/EDGE_WO_008_REPORT.md`
  - **严禁触碰**：`edge/cpp/`（由并行窗口 `EDGE-04` 独占）、`edge/scripts/`、`backend/`、`frontend/`、`models/`、`data/app.sqlite3`（**严格只读**）、`比赛数据/`（**严格只读**）、`docs/features/edge-cpp-engine/SPEC.md` 及 Phase 1 既有源码（只读复用）。

---

## 1. 业务目标
补齐 Phase 1 在合成样本上的实测空白，用本机已有的真实 WCBA / 冠军杯比赛录像与人工标注跑出可直接用于决策和展示的真实基准：
1. 实现只读 SQLite 标注导出器，从 `data/app.sqlite3` 自动抽取已确认哨声与人工驳回难负例；
2. 用真实比赛音轨（涵盖哨声与赛场欢呼/拍球/底噪）对 `frame_mn10_mel.onnx` 重新执行 INT8 静态 QDQ 校准，并与 Phase 1 合成校准集对比精度改善；
3. 在真实比赛录像上跑通 `FP32 Pure-Mel ONNX` vs `INT8 Pure-Mel ONNX` 的 `clean` 与 `-5 / 0 / 5 / 10 dB` 动态加噪 `Recall vs. FA/h` 完整对照基准报告。

---

## 2. 冻结契约与实现要求（详见 `docs/features/edge-cpp-engine/SPEC.md` 第 7.3 节）

### 2.1 只读 SQLite 标注导出器（`edge/python_eval/export_sqlite_gt.py`）
- 必须使用 `sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)` 严格只读连接，绝不写入数据库。
- 关联 `media_files` 与 `whistle_events` 表：
  - 解析媒体文件路径：优先检查 `<media_root>/<relative_path>`（默认 `media_root = 比赛数据/`），不存在时再检查 `external_path`（存在则可用，不存在则标记 `media_exists=false` 并优雅跳过，不崩溃）。
  - 正例提取：`status IN ('confirmed', 'clipped')`（或 `source == 'manual'`），按 `whistle_time_sec` 升序去重导出 `<media_id>_gt.csv`（列 `whistle_time_sec,status,confidence`）。
  - 人工驳回难负例提取：`status == 'dismissed'`，导出 `<media_id>_hard_neg.csv`（列 `hard_negative_time_sec,status,confidence`）。
  - 输出 `real_match_manifest.json`（汇总每条媒体的 `media_id`, `path`, `media_exists`, `duration_sec`, `positive_count`, `dismissed_count`, `gt_csv`, `hard_neg_csv`）。

### 2.2 真实比赛 INT8 重校准与 Recall-FA/h 基准（`edge/python_eval/real_match_benchmark.py`）
- 复用 Phase 1 的 `edge.python_eval.mel_frontend`、`noise_mixer`、`eval_harness` 与 `quantize_and_bench`（**不修改** Phase 1 原文件）。
- 核心流程：
  1. 读取 `real_match_manifest.json` 中 `media_exists == true` 的真实比赛视频；
  2. 从所有可用真实比赛音轨均匀/覆盖哨声窗口切出 `N` 个 10s 真实 Mel 校准窗（例如 16–32 窗，不足时滑窗重叠切分），调用 `quantize_static`（QDQ，`QUInt8` 激活 + 逐通道 `QInt8` 权重）产出真实校准版 `frame_mn10_mel_int8_realcal.onnx`（同时可生成更新版 RKNN `calibration/*.npy` 与 `dataset.txt`）；
  3. 对比 **合成校准 INT8** vs **真实比赛校准 INT8** 在真实比赛音轨上的 `logits_mae`、`probs_max_abs_err`、`cosine_similarity`；
  4. 对存在正例标注的真实比赛录像，使用真实背景段（如无哨声片段或另一段比赛背景音）作为真实噪声源，分别评测 `FP32 Pure-Mel ONNX` 与 `INT8 (Real-Cal) Pure-Mel ONNX` 在 `clean` 及 `-5 / 0 / 5 / 10 dB` 下的 `Recall / F1 / FA/h / 最优阈值`；
  5. 输出 `real_match_benchmark.json` 与可读性极强的 `real_match_benchmark.md` 对照表。

---

## 3. 测试与交付门槛
1. **Python 解释器**：必须使用 `backend/.venv/Scripts/python.exe`。
2. **隔离测试（`edge/python_eval/tests/test_sqlite_and_real_bench.py`）**：
   - 使用 `tmp_path` 构造临时测试 SQLite 库（包含 `confirmed`/`clipped`/`dismissed` 与缺失路径媒体），验证 `export_sqlite_gt.py` 只读导出、`media_exists` 优雅跳过、CSV 格式与排序；
   - 验证 `real_match_benchmark.py` 在小型合成/临时媒体上完整跑通重校准与 `real_match_benchmark.json/.md` 生成，不污染真实 `data/` 或 `比赛数据/`。
3. **真实比赛实跑**：
   - 使用本机 `data/app.sqlite3` + `比赛数据/` + `data/edge_phase1_artifacts/frame_mn10_mel.onnx` 实际跑通一次完整导出与真实比赛基准（输出目录放在 `$env:TEMP\edge05-real-bench` 仓库外临时目录）；
   - 运行 `backend/.venv/Scripts/python.exe -m pytest edge/python_eval/tests -v` 全部通过（零失败、零未预期跳过）。
4. **交付报告**：写入 `docs/features/edge-cpp-engine/reports/EDGE_WO_008_REPORT.md`，贴出真实 SQLite 导出统计、合成校准 vs 真实校准 INT8 误差对比表、以及真实 WCBA 比赛在 `clean / -5 / 0 / 5 / 10 dB` 下的 `FP32 vs INT8` `Recall / F1 / FA/h` 对照表，末尾附交接卡片。
