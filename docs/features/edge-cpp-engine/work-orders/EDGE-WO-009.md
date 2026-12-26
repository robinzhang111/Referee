# EDGE-WO-009：声学前端增强消融闭环（RIR 混响 + AGC + 流式去混响/谱增强 + C++ `<1e-4` 对齐）

- **所属分支**：`feat/edge-cpp-engine`
- **承接窗口**：Codex `EDGE-06`
- **独占写边界**：
  - `edge/python_eval/audio_frontend.py`（新增）
  - `edge/python_eval/rir_ablation.py`（新增）
  - `edge/python_eval/tests/test_audio_frontend_ablation.py`（新增）
  - `edge/cpp/include/edge/audio_frontend.hpp`（新增）
  - `edge/cpp/src/dsp/audio_frontend.cpp`（新增）
  - `edge/cpp/tests/test_audio_frontend_golden.cpp`（新增）
  - `edge/cpp/CMakeLists.txt`（仅在末尾追加新源文件与测试目标，严禁破坏既有目标）
  - `docs/features/edge-cpp-engine/reports/EDGE_WO_009_REPORT.md`（交付报告）
  - **严禁触碰**：`backend/`、`frontend/`、`.github/`、`edge/Dockerfile`、`edge/scripts/` 及既有 Phase 1–4 源码文件。

---

## 1. 业务与求职目标
针对真实大球馆远机位强混响漏检与车载座舱音频前端场景（经典 DSP + 神经网络协同），在现有 `edge/` 底座上补齐「RIR 混响合成 → 前端 DSP 消融评测 → 因果流式 C++17 移植与数值对齐」完整闭环。

---

## 2. 冻结契约与实现要求

### 2.1 确定性球馆 RIR 混响与声学前端（`edge/python_eval/audio_frontend.py`）
1. **RIR 房间冲激响应合成**：
   - `synthesize_rir(rt60_sec: float, sample_rate: int = 16000, direct_to_reverb_db: float = 0.0, seed: int = 42) -> np.ndarray`
   - `apply_rir(waveform: np.ndarray, rir: np.ndarray) -> np.ndarray`（线性卷积截取同长、能量归一化防削波，纯 NumPy 实现）。
2. **三档可切换因果流式前端 `apply_frontend(waveform, mode, config)`**：
   - `mode = "none"`：直通基线；
   - `mode = "agc"`：高通滤波（与现有 `FrontendGate` 同阶 2 阶 Butterworth 1500 Hz）+ 逐帧（`hop=160`）RMS 自动增益控制 AGC（目标 RMS、attack/release 一阶指数平滑、最大增益上限 + soft/hard 限幅至 `[-1, 1]`）；
   - `mode = "agc_dereverb"`：在 `agc` 基础上叠加**纯因果流式频域去混响/谱减增强**（512 点 Hann 窗 FFT / 160 点步长，仅依赖历史帧指数平滑迟滞尾音估计与谱下限 floor，经 OLA 重建回时域；无未来帧前瞻，确保 C++17 零堆分配流式 1:1 复现）。
3. **跨语言 Golden 导出**：
   - `export_frontend_golden(output_dir: Path, seed: int = 42)`：生成含混响与噪声的确定性测试波形，并导出 `input_pcm.bin`、`out_agc.bin`、`out_agc_dereverb.bin`（`float32` 小端）及 `frontend_golden.json`（含冻结参数）。

### 2.2 消融评测 CLI（`edge/python_eval/rir_ablation.py`）
- 提供 CLI `python -m edge.python_eval.rir_ablation`（支持 `--synthetic-smoke` 离线合成哨声快速验证及 `--manifest` 真实音轨评测）：
  - 在多组 `RT60`（默认 `0.3s, 0.8s, 1.4s`）与多组 `SNR`（默认 `0 dB, 5 dB`）组合下，自动对比 `none` vs `agc` vs `agc_dereverb` 的 `Recall`、`FA/h` 与 `F1`；
  - 输出结构化 `ablation_report.json` 与 `ablation_report.md` 对照表。

### 2.3 C++17 流式前端移植与数值对齐（`edge/cpp/`）
- 在 `edge/cpp/include/edge/audio_frontend.hpp` 与 `src/dsp/audio_frontend.cpp` 实现 `edge::AudioFrontend`：
  - 复用 `fft512`（零外部依赖）；初始化时预分配全部工作缓冲，逐帧 `ProcessHop(const float* in_160, float* out_160)` **禁止任何 `new/malloc`**；
  - 精确对齐 Python `agc` 与 `agc_dereverb` 数学公式。
- 在 `edge/cpp/tests/test_audio_frontend_golden.cpp` 新增 GoogleTest：
  - 读取 Golden 二进制测试数据，验证 `agc` 与 `agc_dereverb` 输出相对 Python 最大绝对误差 **`< 1e-4`**；
  - 验证连续处理长流不产生 NaN/Inf、无越界且能量稳定。

---

## 3. 测试与验收标准
1. Python 专项测试 `edge/python_eval/tests/test_audio_frontend_ablation.py` 全绿（覆盖 RIR 确定性、3 档前端输出合法性、`rir_ablation --synthetic-smoke` 报告生成、Golden 导出）；
2. 在本机执行 CMake 构建与 `ctest --output-on-failure`（包含新增 `test_audio_frontend_golden.cpp`），全绿；
3. 回归 `edge/python_eval/tests` 全部既有测试零失败；
4. 输出精简交付报告 `docs/features/edge-cpp-engine/reports/EDGE_WO_009_REPORT.md`（附消融实测表与 Python-C++ 最大误差实测值）及交接卡片。
