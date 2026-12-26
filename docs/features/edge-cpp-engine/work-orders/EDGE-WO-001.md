# EDGE-WO-001：冻结 Mel 前端、多信噪比动态加噪、Recall vs. FA/h 评测 Harness 与难例回流 CLI

- **所属分支**：`feat/edge-cpp-engine`
- **承接窗口**：Codex `EDGE-01 | Phase1评测飞轮与量化`
- **独占写边界**：
  - `edge/python_eval/__init__.py`
  - `edge/python_eval/mel_frontend.py`
  - `edge/python_eval/noise_mixer.py`
  - `edge/python_eval/eval_harness.py`
  - `edge/python_eval/hard_negative.py`
  - `edge/python_eval/tests/test_mel_frontend.py`
  - `edge/python_eval/tests/test_noise_mixer.py`
  - `edge/python_eval/tests/test_eval_harness.py`
  - `edge/python_eval/tests/test_hard_negative.py`
  - `docs/features/edge-cpp-engine/reports/EDGE_WO_001_REPORT.md`
  - **严禁触碰**：`backend/`、`frontend/`、`scripts/`、`training/`、`models/`（仅只读读取 `models/frame_mn10.onnx` 与 `.meta.json`）、`docs/features/edge-cpp-engine/SPEC.md` 及其他并行窗口目录。

---

## 1. 业务目标
建立 Phase 1 离线评测底座与难例回流闭环：
1. 实现与 `models/frame_mn10.onnx`（见 `training/whistle_3090/export_onnx.py`）数学完全一致的纯 NumPy Mel 前端模块，供评测、骨干导出与 Golden 生成复用；
2. 构建固定种子的多信噪比（`-5 / 0 / 5 / 10 dB`）动态加噪合成器；
3. 构建工业级 `Recall vs. FA/h` 评测 Harness CLI（单次推理缓存概率曲线 + 多阈值滞回扫描 + JSON/Markdown 报告）；
4. 构建误报（Hard Negative）切片回流工具，产出直接兼容 `training/whistle_3090/dataset.py` 的 `hard_negatives.csv` 与音频切片。

---

## 2. 冻结契约与实现要求（详见 `docs/features/edge-cpp-engine/SPEC.md` 第 4 节）

### 2.1 冻结 Mel 前端（`edge/python_eval/mel_frontend.py`）
- 仅依赖 `numpy` 与 Python 标准库（**禁止**引入 `torch`/`torchaudio`/`librosa` 作为硬依赖）。
- 导出 `MelFrontendConfig`（`dataclass(frozen=True)`）与常量 `FRAME_MN10_CONFIG`：
  - `sample_rate=16000`, `preemphasis=0.97`, `pad_mode="reflect"`, `pad_left=256`, `pad_right=256`
  - `n_fft=512`, `win_length=400`, `window_type="hann_symmetric_zero_padded"`, `hop_length=160`
  - `n_mels=128`, `fmin=0.0`, `fmax=7000.0`, `mel_scale="kaldi_htk"`
  - `log_eps=1e-7`, `log_offset=4.5`, `log_scale=5.0`
- 数学实现必须严格遵循 `SPEC.md` 4.1：
  1. `build_hann_window(config) -> np.ndarray`：`float32 [512]`，中间 400 点为对称 Hann 窗 `0.5 - 0.5 * cos(2*pi*m / 399)`，左右各补 56 个 `0.0`。
  2. `build_kaldi_mel_filterbank(config) -> np.ndarray`：`float32 [128, 257]`，按 Kaldi HTK 公式 `1127.0 * ln(1.0 + f / 700.0)` 在 `k=0..255` 构建三角滤波权重，Nyquist 列 `k=256` 置 `0.0`。
  3. `compute_log_mel(waveform: np.ndarray, config: MelFrontendConfig = FRAME_MN10_CONFIG) -> np.ndarray`：
     - 输入 1D `float32` 波形（如 `[160000]`），先做一阶预加重 `y = x[1:] - 0.97 * x[:-1]`；
     - `np.pad(y, (256, 256), mode="reflect")`；
     - 滑窗 `n_fft=512, hop_length=160`，乘以 `window`，计算 `rfft` 未归一化功率谱 `Re^2 + Im^2`；
     - 矩阵乘 `H @ power.T` 得到 `[128, T]`；
     - 对数归一化 `(np.log(np.maximum(mel, 1e-7)) + 4.5) / 5.0`，返回 `C-contiguous float32 [128, T]`（160000 采样点时精确为 `[128, 1000]`）。
  4. 提供 `to_b1ft(mel: np.ndarray) -> np.ndarray` 返回 `[1, 1, 128, T]` `float32`。

### 2.2 多信噪比动态加噪合成器（`edge/python_eval/noise_mixer.py`）
- 函数接口：
  - `mix_at_snr(clean: np.ndarray, noise: np.ndarray, snr_db: float, *, event_times_sec: Sequence[float] = (), sample_rate: int = 16000, event_window_sec: float = 0.25, seed: int = 42) -> np.ndarray`
  - 若 `noise` 短于 `clean`，循环平铺；若长于 `clean`，用 `np.random.default_rng(seed)` 确定性随机截取等长片段。
  - 信号 RMS 取自 `event_times_sec` 对应的 `[t, t + event_window_sec]` 活跃区（若无事件或活跃区为空则取全段，分母保护 `eps=1e-12`）；若 `noise` 全零则直接返回 `clean.copy()`。
  - 混合后 `np.clip(..., -1.0, 1.0).astype(np.float32)`。
- 提供 WAV 读写辅助（基于标准库 `wave` 支持 16kHz mono PCM16 读写，以及可选 `ffmpeg` 解码任意音视频为 16kHz mono float32 PCM）和 CLI 入口（支持批量生成 `-5 / 0 / 5 / 10 dB` 混合 WAV 与 `mix_manifest.json`）。

### 2.3 Recall vs. FA/h 评测 Harness CLI（`edge/python_eval/eval_harness.py`）
- 支持对**波形输入 ONNX**（如 `models/frame_mn10.onnx`）及**纯 Mel 输入 ONNX**（`input_kind="log_mel"`，供 `EDGE-WO-002` 与回归复用）统一推理，返回 `(times_sec, probs, elapsed_sec)`；支持滑窗分块推理（`chunk_sec=10.0, overlap_sec=1.0`，边界拼接语义对齐 `backend/app/detectors/whistle_onnx.py`）。
- 滞回解码 `decode_hysteresis(...)` 与 1-to-1 贪心最近邻事件匹配 `match_events(gt_times, pred_times, duration_sec, tolerance_sec=0.25)` 必须与 `SPEC.md` 4.4 一致。
- `sweep_thresholds(times_sec, probs, gt_times, duration_sec, ...)`：
  - 单次推理后在阈值网格（默认 `0.05..0.95` 步长 `0.05`）上计算全套指标：`tp, fp, fn, gt_count, pred_count, precision, recall, f1, fa_per_hour, mean_abs_error_sec, median_abs_error_sec`。
  - 计算 `best_f1` 工作点，以及 `fa_per_hour <= target_fa_per_hour`（默认 `2.0`）约束下最高 `recall` 的推荐工作点 `best_recall_at_target_fa`。
- CLI 参数（`python -m edge.python_eval.eval_harness`）：
  - `--model-path`（必填）、`--meta-path`（可选，默认同名 `.meta.json`）、`--audio`（必填）、`--ground-truth`（CSV/JSON，兼容 `time_sec` / `whistle_time_sec` 与 `MM:SS.s`）
  - `--noise-audio`（可选，提供时自动评测 `clean` + `--snr-levels -5 0 5 10`；不提供时仅评测 `clean`）
  - `--seed 42`、`--tolerance 0.25`、`--target-fa-per-hour 2.0`、`--output-dir`（输出 `report.json` 与 `report.md`）。

### 2.4 难例回流 CLI（`edge/python_eval/hard_negative.py`）
- CLI 入口：`python -m edge.python_eval.hard_negative --report <report.json> --audio <source_wav_or_media> --output-dir <out_dir> [--snr clean] [--pre-pad 1.0] [--post-pad 1.0] [--dedup-sec 0.5]`。
- 读取 `report.json` 中推荐工作点（或 `--threshold` 指定点）的 `false_positives`，按 `[t - pre_pad, t + post_pad]` 截断到 `[0, duration]` 切片保存至 `<out_dir>/clips/hn_<idx>_<time_ms>ms.wav`，并写出 `<out_dir>/hard_negatives.csv`（必含 `hard_negative_time_sec,source_audio,peak_prob,snr_db,clip_path` 列，按时间升序且按 `--dedup-sec` 去重，直接兼容 `training/whistle_3090/dataset.py::read_manifest`）。

---

## 3. 环境、测试与交付门槛
1. **Python 解释器**：必须使用仓库 `backend/.venv/Scripts/python.exe`（严禁使用系统 PATH 中的 Python 3.8）。
2. **隔离测试**：所有测试放在 `edge/python_eval/tests/`，使用 `tmp_path` 隔离文件，严禁污染 `data/`、`models/` 或 `比赛数据/`。
   - `test_mel_frontend.py`：校验 `FRAME_MN10_CONFIG` 形状 `[128, 1000]`、窗函数对称性、Kaldi 滤波器组边界（`H[:, 256] == 0`）、全零输入输出 `(ln(1e-7)+4.5)/5.0`、确定性。
   - `test_noise_mixer.py`：校验固定种子可复现性、各 SNR（`-5/0/5/10 dB`）实测信噪比误差 `< 0.5 dB`、静音噪声与短噪声循环边界。
   - `test_eval_harness.py`：覆盖滞回解码、贪心匹配边界（含 `tolerance` 边界与重复时间戳）、阈值扫描、`fa_per_hour` 计算、`report.json`/`report.md` 生成（使用合成概率曲线 + Mock/真实 ONNX 烟测）。
   - `test_hard_negative.py`：覆盖切片边界截断（起点/终点越界保护）、去重逻辑与 `hard_negatives.csv` 字段校验。
3. **交付自检**：运行 `backend/.venv/Scripts/python.exe -m pytest edge/python_eval/tests` 必须全部通过（零失败、零未预期跳过）。
4. **交付报告**：输出精简报告至 `docs/features/edge-cpp-engine/reports/EDGE_WO_001_REPORT.md`，包含改动/新增文件清单、实际执行的命令与测试输出、差异/边界与阻塞项，并在回复末尾附「✅ 本窗口任务已完成 · 下一步指引」交接卡片。
