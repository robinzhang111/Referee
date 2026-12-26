# EDGE-WO-003：CMake 双目标骨架、AudioSource、SPSC 无锁队列与 C++ 流式 Mel `< 1e-4` Golden 对齐

- **所属分支**：`feat/edge-cpp-engine`
- **承接窗口**：Codex `EDGE-02 | Phase2端侧C++音频引擎`
- **前置资产**：Phase 1 已验收，持久化 Golden 对齐包位于 `data/edge_phase1_artifacts/golden/`，纯 Mel ONNX 模型位于 `data/edge_phase1_artifacts/frame_mn10_mel.onnx`。
- **独占写边界**：
  - `edge/cpp/CMakeLists.txt`
  - `edge/cpp/include/edge/audio_source.hpp`
  - `edge/cpp/include/edge/spsc_ring_buffer.hpp`
  - `edge/cpp/include/edge/streaming_mel.hpp`
  - `edge/cpp/src/audio/wav_audio_source.cpp`
  - `edge/cpp/src/audio/alsa_audio_source.cpp`
  - `edge/cpp/src/dsp/fft512.hpp`
  - `edge/cpp/src/dsp/fft512.cpp`
  - `edge/cpp/src/dsp/streaming_mel.cpp`
  - `edge/cpp/tests/test_spsc_and_audio.cpp`
  - `edge/cpp/tests/test_streaming_mel_golden.cpp`
  - `docs/features/edge-cpp-engine/reports/EDGE_WO_003_REPORT.md`
  - **严禁触碰**：`backend/`、`frontend/`、`edge/python_eval/`、`edge/cpp/src/media/`、`edge/scripts/`、`models/`、`docs/features/edge-cpp-engine/SPEC.md`。

---

## 1. 业务目标
搭建 RK3588 端侧 C++17 音频引擎基础底座（Host-First），完成音频采集抽象、无锁并发队列以及与 Phase 1 数值逐帧对齐（`< 1e-4`）的零堆分配 C++ 流式 Mel 前端。

---

## 2. 冻结契约与实现要求（详见 `docs/features/edge-cpp-engine/SPEC.md` 第 4、5 节）

### 2.1 CMake 双目标工程（`edge/cpp/CMakeLists.txt`）
- 启用 C++17（`CMAKE_CXX_STANDARD 17`），定义 `BUILD_TARGET` 选项（`HOST` 默认 / `RK3588`）。
- 仅在 `BUILD_TARGET=RK3588`（或 Linux 检测到 `asound` 且显式开启）时编译链接 `ALSA`（`-DEDGE_ENABLE_ALSA=1`）和 `RKNN`（`-DEDGE_ENABLE_RKNN=1`）。
- GoogleTest 集成：优先 `find_package(GTest QUIET)`，未找到时通过 `FetchContent` 拉取或支持 `-DEDGE_GTEST_DIR=<local_path>` 离线接入；开启 `enable_testing()` 与 `ctest`。
- 构建静态核心库 `edge_audio_core`（供后续 `EDGE-WO-004` 和 Phase 3 链接）。

### 2.2 `IAudioSource` 与 `WavAudioSource` / `AlsaAudioSource`
- 实现 `SPEC.md` 5.2 接口：
  - `WavAudioSource`：纯 C++ 解析 RIFF/WAV 头（校验 `16kHz / mono / PCM16`，跳过扩展 chunk 如 `LIST`/`JUNK`），转换为 `[-1.0, 1.0]` `float32`，支持 `realtime_pacing` 开关（关闭时全速读完供离线单测/回放，开启时按采样率睡眠模拟实时采集），使用 `std::chrono::steady_clock`（Linux 下等价 `CLOCK_MONOTONIC`）生成 `monotonic_ns`。
  - `AlsaAudioSource`：以 `#ifdef EDGE_ENABLE_ALSA` 包裹真实 `libasound` 采集逻辑，宿主机下编译无依赖报错。

### 2.3 `SpscRingBuffer<T>`（`include/edge/spsc_ring_buffer.hpp`）
- Header-only 模板类，容量向上取整为 2 的幂（构造期一次分配，之后零堆分配）。
- 读写索引 `alignas(64) std::atomic<size_t>` 消除缓存行伪共享，使用 `memory_order_acquire` / `memory_order_release`。
- 提供 `Push`、`Pop`、`PushBulk`、`PopBulk`、`AvailableRead`、`AvailableWrite`、`Capacity`、`Reset`。

### 2.4 C++ 流式 Mel 提取器（`fft512` + `streaming_mel`）
- **512 点实数 FFT**（`src/dsp/fft512.hpp/.cpp`）：纯 C++17 Radix-2 Cooley-Tukey 实现，构造期预计算位反转表与旋转因子表，热路径零堆分配；输出 257 点单边功率谱 `Re^2 + Im^2`。
- **`StreamingMelExtractor`**（严格遵循 `SPEC.md` 4.1 `frame_mn10_mel_v1`）：
  - 构造期预计算 `hann_window[512]` 与 `mel_filterbank[128 * 257]`（注意与 Phase 1 一致的 float32 Kaldi HTK 计算精度，确保与 `mel_filterbank.f32` 误差 `< 1e-5`）。
  - `ExtractChunk(const float* pcm, size_t num_samples, float* out_b1ft)`：执行 `0.97` 预加重、`reflect(256, 256)` 填充、STFT、功率谱、Mel 滤波、`(log(max(mel, 1e-7)) + 4.5) / 5.0`，输出 `[128, T]`（`160000` 采样点产出 `128 * 1000`）。
  - `PushSamples(const float* pcm, size_t num_samples, float* out_frames_ft_or_tf, size_t max_frames) -> size_t`：连续流式接口，内部维护 `prev_sample_` 与 512 点固定环形滑窗，每满 `hop_length=160` 采样产出 1 帧 128 维 LogMel，**热路径零堆分配**。

---

## 3. 测试与交付门槛
1. **`test_spsc_and_audio.cpp`**：
   - SPSC 队列边界测试（空/满/回绕）+ 双线程并发压力测试（100 万采样点零丢包、零乱序）。
   - `WavAudioSource` 读取 `data/edge_phase1_artifacts/golden/cases/tone_3200hz_noisy/pcm.wav`，校验总采样点数 `160000`、与 `pcm.f32` 误差 `< 1/32768 + 1e-6`、时间戳单调递增。
2. **`test_streaming_mel_golden.cpp`（核心红线测试）**：
   - 从环境变量 `EDGE_GOLDEN_DIR`（默认 `<repo>/data/edge_phase1_artifacts/golden`）读取：
     - 校验 C++ 生成的 `hann_window` 与 `hann_window.f32` 最大绝对误差 `< 1e-5`；
     - 校验 C++ 生成的 `mel_filterbank` 与 `mel_filterbank.f32` 最大绝对误差 `< 1e-5`；
     - 对全部 3 组 Golden 用例（`silence`、`tone_3200hz_noisy`、`multi_burst_snr0`），调用 `ExtractChunk(pcm.f32)` 并与 `mel.f32` 逐元素比对，断言 **`max_abs_err < 1e-4`**；
     - 校验 `PushSamples` 流式逐块推入（例如每次 160 / 512 采样）后，去除首尾 reflect 边界帧（如第 `2..997` 帧）与离线 `ExtractChunk` 最大绝对误差 **`< 1e-4`**。
3. **编译与测试自检**：
   - 使用宿主机 CMake + C++17 编译器编译 `BUILD_TARGET=HOST` 并运行 `ctest --output-on-failure` 全绿（若宿主机缺 `cmake` 或编译器异常，在报告中准确记录环境排查结果与实际执行的构建命令）。
4. **交付报告**：写入 `docs/features/edge-cpp-engine/reports/EDGE_WO_003_REPORT.md`，贴出三组 Golden 用例的实测最大绝对误差表，并在末尾附交接卡片。
