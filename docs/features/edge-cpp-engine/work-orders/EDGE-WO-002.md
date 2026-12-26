# EDGE-WO-002：纯 Mel 骨干 ONNX/RKNN 导出、量化掉点基准与 Golden 对齐包生成器

- **所属分支**：`feat/edge-cpp-engine`
- **承接窗口**：Codex `EDGE-01 | Phase1评测飞轮与量化`
- **前置依赖**：依赖 `EDGE-WO-001` 的 `edge/python_eval/mel_frontend.py` 与 `edge/python_eval/eval_harness.py`（均在同一 `EDGE-01` 窗口内顺序完成）。
- **独占写边界**：
  - `edge/python_eval/export_mel_backbone.py`
  - `edge/python_eval/quantize_and_bench.py`
  - `edge/python_eval/generate_golden.py`
  - `edge/python_eval/tests/test_export_mel_backbone.py`
  - `edge/python_eval/tests/test_quantize_and_bench.py`
  - `edge/python_eval/tests/test_generate_golden.py`
  - `docs/features/edge-cpp-engine/reports/EDGE_WO_002_REPORT.md`
  - **严禁触碰**：`backend/`、`frontend/`、`scripts/`、`training/`、`models/`（只读读取 `models/frame_mn10.onnx` 与 `.meta.json`）、`docs/features/edge-cpp-engine/SPEC.md` 及其他并行窗口目录。

---

## 1. 业务目标
打通 Phase 1 到 Phase 2 的模型资产与跨语言数值基准：
1. 将现有 `models/frame_mn10.onnx`（waveform 输入）无损拆分为**静态 Mel 输入 → Logits 输出**的纯骨干模型 `frame_mn10_mel.onnx`（FP32），并验证 `NumPy Mel + frame_mn10_mel.onnx` 与原始 `models/frame_mn10.onnx` 端到端最大绝对误差 **`< 1e-4`**；
2. 打通 ONNX INT8（静态 QDQ 量化）与 RKNN INT8（生成完整 RKNN 转换脚本、校准集列表与宿主机 `--dry-run` 验证）链路，输出 FP32 vs INT8 精度掉点与延迟对照报告；
3. 生成 Phase 2 C++ GoogleTest 所需的跨语言 Golden 对齐包（`manifest.json`、`mel_filterbank.f32`、`hann_window.f32` 与多场景 `pcm/mel/logits/probs` 二进制张量及 SHA-256）。

---

## 2. 冻结契约与实现要求（详见 `docs/features/edge-cpp-engine/SPEC.md` 第 4 节）

### 2.1 纯 Mel 骨干导出（`edge/python_eval/export_mel_backbone.py`）
- **优先路线（Zero-PyTorch ONNX 图裁剪）**：
  - 直接解析 `models/frame_mn10.onnx`，定位内置 Mel 前端归一化完成后的 `B1FT` 张量节点（即 `(log(clamp_min(1e-7)) + 4.5) / 5.0` 经 `Unsqueeze` 变为 `[1, 1, 128, 1000]` 进入 `self.core` 卷积骨干的边界），裁剪出纯骨干子图并重命名输入为 `"mel"`（`float32 [1, 1, 128, 1000]`）、输出为 `"logits"`（`float32 [1, 250, 1]`）。
  - **重要**：同时核查 `models/frame_mn10.onnx` 内置的 `mel` 滤波器与 `window` 权重与 `edge/python_eval/mel_frontend.py` 的最大绝对误差（要求 `< 1e-5`），确保冻结前端与原图权重逐元素一致！
  - 若 `onnx` 包未安装在 `backend/.venv` 中，可通过 `backend/.venv/Scripts/python.exe -m pip install onnx` 安装轻量 `onnx`（禁止在 Windows `.venv` 中强装庞大的 `torch` 或仅限 Linux 的 `rknn-toolkit2`）。
- 导出产物（写入 `--output-dir`，默认不污染 `models/`）：
  - `frame_mn10_mel.onnx`
  - `frame_mn10_mel.meta.json`（含 `input_kind="log_mel"`, `input_layout="B1FT"`, `input_name="mel"`, `input_shape=[1, 1, 128, 1000]`, `output_name="logits"`, `output_layout="BTC"`, `output_shape=[1, 250, 1]`, `output_activation="sigmoid"`, `target_class_indices=[0]`, `frame_step_sec=0.04`, `source_waveform_onnx_sha256`, `sha256`, 以及完整 `frontend` 参数）。
- **端到端强制校验**：导出脚本自动用至少 3 组确定性用例（全零静音、3.2kHz 合成哨音+噪声、多段哨音+噪声）比对 `models/frame_mn10.onnx(pcm)` vs `frame_mn10_mel.onnx(compute_log_mel(pcm))`，若任一用例 `max_abs_error >= 1e-4` 则直接报错失败并清理半成品。

### 2.2 多后端量化与掉点对照基准（`edge/python_eval/quantize_and_bench.py`）
- **ONNX INT8 量化（Host 可直接实跑）**：
  - 使用 `onnxruntime.quantization`（`quantize_static` + `CalibrationDataReader`，支持 `QDQ` / `QOperator`，默认 `QDQ` + `QuantType.QInt8`/`QUInt8`），利用确定性合成+可选真实音频的 Mel 校准集（默认 16–32 个 `[1, 1, 128, 1000]` 样本）导出 `frame_mn10_mel_int8.onnx` 与 `.meta.json`。
  - 计算 FP32 vs INT8 指标对照：`logits_max_abs_err`、`logits_mae`、`probs_max_abs_err`、`cosine_similarity`、CPU 单次推理平均延迟（ms）与模型体积（MB）；若提供标注音频，同步调用 `eval_harness` 输出 `Recall / F1 / FA/h` 掉点对照。
- **RKNN INT8 导出适配器（Linux x86_64 实跑 + Windows Host `--dry-run`）**：
  - 生成校准集 `.npy` 文件与 `dataset.txt`（每行一个 `[1, 1, 128, 1000]` `.npy` 路径）；
  - 生成完整的 `rknn_export_config.json` 与可执行转换逻辑（`target_platform="rk3588"`, `quantized_dtype="asymmetric_quantized-8"`, `mean_values` / `std_values` 置空因为 Mel 已在前端归一化）；
  - 当 `rknn.api` 未安装（如 Windows 宿主机）或传入 `--dry-run` 时，优雅生成 `rknn_export_plan.json`、`dataset.txt` 与可直接在 Linux 宿主机执行的转换脚本 `convert_to_rknn.py`，并在基准报告中标注 RKNN 状态为 `pending_linux_rknn_toolkit2` 而非崩溃。
- 输出 `quant_benchmark.json` 与 `quant_benchmark.md`（包含 `FP32 Waveform ONNX`、`FP32 Pure-Mel ONNX`、`INT8 Pure-Mel ONNX`、`INT8 RKNN (RK3588)` 对照表）。

### 2.3 Golden 对齐包生成器（`edge/python_eval/generate_golden.py`）
- 严格遵循 `SPEC.md` 4.3 目录与二进制契约：
  - 输出 `manifest.json`、`mel_filterbank.f32`（`[128, 257]`）、`hann_window.f32`（`[512]`）；
  - 默认生成 3 组确定性用例（`seed=42`）：`silence`、`tone_3200hz_noisy`、`multi_burst_snr0`，并支持 `--extra-wav <path>` 追加真实音频切片（自动裁切/补零至 160000 采样点）；
  - 每个用例输出 `pcm.wav`（16kHz mono PCM16）、`pcm.f32`、`mel.f32`、`logits.f32`、`probs.f32`，全部记录 `shape` 与 `sha256` 到 `manifest.json`；
  - 生成完成后自动执行只读回验（校验所有文件 SHA-256、reshape 维度、以及 `mel_backbone` 与 `waveform_onnx` 的 `max_abs_error < 1e-4`）。

---

## 3. 环境、测试与交付门槛
1. **Python 解释器**：必须使用 `backend/.venv/Scripts/python.exe`。
2. **隔离测试**（全部放 `edge/python_eval/tests/`，使用 `tmp_path`，不污染 `models/` 或 `data/`）：
   - `test_export_mel_backbone.py`：若 `models/frame_mn10.onnx` 存在，真实执行纯 Mel 骨干裁剪并断言 `max_abs_error < 1e-4`、输入/输出张量名与形状完全匹配契约、以及 `.meta.json` 字段完整。
   - `test_quantize_and_bench.py`：测试 ONNX INT8 量化流程、精度/延迟报告生成，以及 RKNN `--dry-run` 模式产出 `dataset.txt` / `convert_to_rknn.py` / `quant_benchmark.md`。
   - `test_generate_golden.py`：测试 Golden 包生成、二进制 `.f32` 字节数精确匹配 `prod(shape) * 4`、SHA-256 自检、`pcm.wav` 采样率/声道校验、以及 `< 1e-4` 回验通过。
3. **交付自检**：
   - 运行 `backend/.venv/Scripts/python.exe -m pytest edge/python_eval/tests` 全部通过（零失败、零未预期跳过）；
   - 实际对 `models/frame_mn10.onnx` 跑通一次导出 + INT8 量化 + Golden 生成（输出至临时目录或 `data/edge_phase1_smoke/`），在报告中贴出实测的 `FP32 Mel 误差`、`FP32 vs INT8 掉点与延迟对照表` 及 `Golden 回验结果`。
4. **交付报告**：输出精简报告至 `docs/features/edge-cpp-engine/reports/EDGE_WO_002_REPORT.md`，并在末尾附「✅ 本窗口任务已完成 · 下一步指引」交接卡片。
