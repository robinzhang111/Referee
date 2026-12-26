# EDGE-WO-004：前端能量门控、ONNX/RKNN 双后端推理、防抖状态机与延迟/RTF 性能探针

- **所属分支**：`feat/edge-cpp-engine`
- **承接窗口**：Codex `EDGE-02 | Phase2端侧C++音频引擎`
- **前置依赖**：依赖 `EDGE-WO-003` 的 `edge_audio_core`（均在同一 `EDGE-02` 窗口内顺序完成）。
- **独占写边界**：
  - `edge/cpp/CMakeLists.txt`（追加 WO-004 目标与可选 ORT/RKNN 探测）
  - `edge/cpp/include/edge/frontend_gate.hpp`
  - `edge/cpp/include/edge/inference_engine.hpp`
  - `edge/cpp/include/edge/trigger_fsm.hpp`
  - `edge/cpp/include/edge/perf_probe.hpp`
  - `edge/cpp/src/dsp/frontend_gate.cpp`
  - `edge/cpp/src/inference/mock_engine.cpp`
  - `edge/cpp/src/inference/onnx_engine.cpp`
  - `edge/cpp/src/inference/rknn_engine.cpp`
  - `edge/cpp/src/app/trigger_fsm.cpp`
  - `edge/cpp/src/app/perf_probe.cpp`
  - `edge/cpp/src/app/main.cpp`
  - `edge/cpp/tests/test_gate_and_fsm.cpp`
  - `edge/cpp/tests/test_engine_and_probe.cpp`
  - `docs/features/edge-cpp-engine/reports/EDGE_WO_004_REPORT.md`
  - **严禁触碰**：`backend/`、`frontend/`、`edge/python_eval/`、`edge/cpp/src/media/`、`edge/scripts/`、`models/`、`docs/features/edge-cpp-engine/SPEC.md`。

---

## 1. 业务目标
在 `EDGE-WO-003` 流式音频与 Mel 底座上补齐端侧实时推理闭环：
1. 实现前端高通滤波 + 能量门控/VAD（静音休眠跳过无效推理，支持开/关对照）；
2. 实现统一 `IInferenceEngine` 抽象，支持 `MockInferenceEngine`、`OnnxInferenceEngine`（CPU 对照）与 `RknnInferenceEngine`（RK3588 NPU）；
3. 实现滞回防抖状态机 `HysteresisTriggerFsm`，输出带单调时钟戳的 `TriggerEvent`（对接 Phase 3）；
4. 实现内置性能探针 `PerfProbe` 与端到端流式推理 CLI `edge_audio_cli`，输出 Mean/P95/P99 延迟、RTF、门控跳过率与 RSS 内存对照报告。

---

## 2. 冻结契约与实现要求（详见 `docs/features/edge-cpp-engine/SPEC.md` 第 5 节）

### 2.1 前端高通滤波与能量门控（`frontend_gate.hpp/.cpp`）
- `FrontendGateConfig`：`enabled=true`、`sample_rate=16000`、`highpass_hz=1500.0f`、`rms_threshold=0.005f`、`hangover_frames=20`（约 0.2s 拖尾防截断）。
- `ProcessFrame(const float* pcm, size_t len, float* out_filtered) -> bool`：
  - 先做一阶/二阶 IIR 高通滤波（状态保存于成员变量，零堆分配），计算滤波后帧 RMS；
  - 若 `enabled == false` 恒返回 `true`；否则 `rms >= rms_threshold` 重置 `hangover` 并返回 `true`，`hangover > 0` 递减并返回 `true`，否则返回 `false`（静音休眠）。
  - 提供统计计数 `TotalFrames()` / `SkippedFrames()` / `SkipRatio()`。

### 2.2 统一推理引擎抽象（`inference_engine.hpp` + `src/inference/`）
- `class IInferenceEngine`：`Init(const EngineConfig&) -> bool`, `Infer(const float* mel_b1ft, size_t mel_size, float* out_logits, size_t logits_size) -> bool`, `BackendName() -> const char*`。
- `MockInferenceEngine`：始终可用，支持注入固定/合成 logits 曲线或简单高频能量映射，供无 ORT SDK 时验证完整端到端流水线。
- `OnnxInferenceEngine`（`#ifdef EDGE_ENABLE_ORT`）：
  - 在 `CMakeLists.txt` 中通过 `-DEDGE_ONNXRUNTIME_ROOT=<path>` 或 `find_path(onnxruntime_c_api.h)` 自动探测；若宿主机存在 ORT C API 头文件与库，则启用编译，加载 `frame_mn10_mel.onnx`，输入 `"mel" [1, 1, 128, 1000]`，输出 `"logits" [1, 250, 1]`，并复用预分配内存避免每次推理重新构造 Env/Session。
- `RknnInferenceEngine`（`#ifdef EDGE_ENABLE_RKNN`）：
  - 对接 RK3588 `librknnrt`（`rknn_init` / `rknn_inputs_set` / `rknn_run` / `rknn_outputs_get` / `rknn_destroy`），输入 `RKNN_TENSOR_FLOAT32` `[1, 1, 128, 1000]`，输出 `[1, 250, 1]`，仅在 `BUILD_TARGET=RK3588` 时链接。

### 2.3 滞回防抖状态机（`trigger_fsm.hpp/.cpp`）
- `TriggerFsmConfig`：`onset_threshold=0.50f`、`offset_threshold=0.25f`、`min_duration_sec=0.12`、`max_duration_sec=3.0`、`merge_gap_sec=0.35`、`frame_step_sec=0.04`。
- `Update(double frame_time_sec, int64_t monotonic_ns, float prob, std::vector<TriggerEvent>& out_events)`（外层传入预留 `reserve()` 的容器，或固定回调，避免热路径反复分配）与 `Flush(...)`。
- 行为语义对齐 Phase 1 `decode_hysteresis`：达到 `onset_threshold` 进入激活态，低于 `offset_threshold` 闭合候选，合并间隔 `<= merge_gap_sec` 的相邻段，过滤 `< min_duration_sec` 或 `> max_duration_sec` 的毛刺误报，输出 `TriggerEvent{trigger_monotonic_ns, onset_sec, end_sec, peak_prob}`。

### 2.4 内置性能探针与 CLI（`perf_probe.hpp/.cpp` + `src/app/main.cpp`）
- `PerfProbe`：记录每窗/每帧耗时（微秒），计算 `mean_ms`、`p50_ms`、`p95_ms`、`p99_ms`、`rtf`（总推理耗时 / 总音频时长）、`gate_skip_ratio`、以及进程 RSS 内存（Windows 使用 `GetProcessMemoryInfo`，Linux 读取 `/proc/self/status` `VmRSS`）。
- 支持导出 `perf_report.json` 与 `perf_report.md`（含 `门控开 vs 门控关` 对照行）。
- `edge_audio_cli`（`src/app/main.cpp`）：支持参数 `--wav <path>`、`--model <onnx_or_rknn>`、`--backend mock|onnx|rknn`、`--gate on|off`、`--perf-out <dir>`，演示完整「音频输入 → SPSC 队列 → 门控 → 流式 Mel → 推理 → 防抖 Trigger → 性能报告」无锁多线程流水线。

---

## 3. 测试与交付门槛
1. **`test_gate_and_fsm.cpp`**：
   - 验证低频噪声（如 200 Hz 正弦）被高通门控抑制、3.2 kHz 哨音通过且 `hangover_frames` 生效、`enabled=false` 时零跳过；
   - 验证 `HysteresisTriggerFsm` 毛刺过滤（`< 0.12s` 不触发）、滞回保持（`0.25..0.50` 不提前断开）、相邻段合并（`<= 0.35s`）、以及 `TriggerEvent` 单调时钟戳正确。
2. **`test_engine_and_probe.cpp`**：
   - 验证 `MockInferenceEngine` + `PerfProbe` 端到端流程与 JSON/Markdown 报告输出；
   - 若 `EDGE_ENABLE_ORT=1` 已启用，加载 `data/edge_phase1_artifacts/frame_mn10_mel.onnx` 对 Golden 3 组用例推理，断言 C++ `logits` 与 `logits.f32` 最大绝对误差 **`< 1e-4`**。
3. **编译与测试自检**：
   - `BUILD_TARGET=HOST` 下 `cmake --build` 与 `ctest --output-on-failure` 全绿；
   - 运行一次 `edge_audio_cli` 对 `data/edge_phase1_artifacts/golden/cases/tone_3200hz_noisy/pcm.wav` 执行 `门控开` vs `门控关` 对照烟测。
4. **交付报告**：写入 `docs/features/edge-cpp-engine/reports/EDGE_WO_004_REPORT.md`，贴出编译目标、测试结果、Golden 对齐误差（若启用 ORT）与 `门控开/关` 性能探针对照表，并在末尾附交接卡片。
