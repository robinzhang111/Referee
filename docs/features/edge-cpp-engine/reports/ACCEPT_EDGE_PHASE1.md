# Phase 1 验收报告（`ACCEPT_EDGE_PHASE1`）

- **所属分支**：`feat/edge-cpp-engine`
- **验收窗口**：`[Gemini] EDGE-00 | 端侧C++引擎总控`
- **验收范围**：`EDGE-WO-001`、`EDGE-WO-002`（承接窗口：`[Codex] EDGE-01 | Phase1评测飞轮与量化`）
- **验收结论**：**✅ 通过（已达 `v1.0-eval` 里程碑门槛）**

---

## 1. 写边界与环境核查

- **Git 分支**：`feat/edge-cpp-engine`（未触碰 `main`）。
- **独占写边界**：所有新增代码严格位于 `edge/python_eval/`，交付报告位于 `docs/features/edge-cpp-engine/reports/`；`backend/`、`frontend/`、`scripts/`、`training/`、`models/` 与 `SPEC.md` 均零修改。
- **依赖完整性**：`backend/.venv/Scripts/python.exe -m pip check` 输出 `No broken requirements found.`（Python 3.14.3，NumPy 2.5.5，ONNX Runtime 1.32.0，ONNX 1.24.0，pytest 9.2.0）。

---

## 2. 自动化测试与端到端复跑验收

1. **全量单元测试**：
   ```text
   backend/.venv/Scripts/python.exe -m pytest edge/python_eval/tests -v
   => 13 passed in 11.98s (0 failed, 0 skipped)
   ```
2. **持久化 Phase 1 产物复跑**（已输出并保留在本地 gitignored 目录 `data/edge_phase1_artifacts/`，供 Phase 2 C++ GoogleTest 直接使用）：
   - 纯 Mel 骨干模型：`data/edge_phase1_artifacts/frame_mn10_mel.onnx` + `.meta.json`
   - 量化与 RKNN 打包目录：`data/edge_phase1_artifacts/quant/`（含 `frame_mn10_mel_int8.onnx`、`dataset.txt`、`calibration/*.npy`、`rknn_export_config.json`、`rknn_export_plan.json`、`convert_to_rknn.py`、`quant_benchmark.json` / `.md`）
   - Golden 对齐包：`data/edge_phase1_artifacts/golden/`（含 `manifest.json`、`mel_filterbank.f32`、`hann_window.f32` 与 3 组用例 `silence` / `tone_3200hz_noisy` / `multi_burst_snr0`）

3. **核心数值对齐与基准实测结果**：
   - **内置权重核对**：Mel 滤波器最大绝对误差 `0.0`，Hann 窗 `1.79e-7`（均 `< 1e-5`）。
   - **Golden 回验**（17 文件 SHA-256 + 维度 + WAV 格式全部通过）：
     - `silence`：Mel 误差 `0.0`，Logits 误差 `0.0`
     - `tone_3200hz_noisy`：Mel 误差 `0.0`，Logits 误差 `1.62e-5`（`< 1e-4`）
     - `multi_burst_snr0`：Mel 误差 `0.0`，Logits 误差 `4.77e-6`（`< 1e-4`）
   - **FP32 vs INT8 对照**（单线程 CPU，10s 窗，5 次预热实测）：
     - `FP32 Waveform ONNX`：`40.79 ms`，`12.08 MB`，相对纯 Mel Logits MAE `1.16e-6`
     - `FP32 Pure-Mel ONNX`：`22.30 ms`，`11.95 MB`（去前端后纯推理提速约 45%）
     - `INT8 Pure-Mel ONNX`：`24.91 ms`，`3.55 MB`（体积压缩 70%，概率最大绝对误差 `0.0032`，余弦相似度 `0.9929`）
     - `INT8 RKNN (RK3588)`：`pending_linux_rknn_toolkit2`（已备齐转换包，待 Linux x86_64 转换及板端实测）

---

## 3. 已知边界与后续衔接
- `data/edge_phase1_artifacts/quant/` 可直接整体拷贝至 Linux x86_64 环境运行 `convert_to_rknn.py` 生成 `.rknn` 模型。
- `data/edge_phase1_artifacts/golden/` 与 `data/edge_phase1_artifacts/frame_mn10_mel.onnx` 已就位，Phase 2（`EDGE-02`）可直接基于该路径执行 C++ 流式 Mel 与推理引擎 `< 1e-4` GoogleTest 对齐。
