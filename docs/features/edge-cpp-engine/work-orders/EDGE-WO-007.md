# EDGE-WO-007：亚秒级静态滑窗推理、真实比赛 MP4 同步喂流与统一多模态守护 CLI

- **所属分支**：`feat/edge-cpp-engine`
- **承接窗口**：Codex `EDGE-04 | Phase4亚秒级滑窗与真流串联`（与 `EDGE-05` 并行）
- **独占写边界**：
  - `edge/cpp/include/edge/sliding_window_detector.hpp`
  - `edge/cpp/src/app/sliding_window_detector.cpp`
  - `edge/cpp/include/edge/media/mp4_replay_feeder.hpp`
  - `edge/cpp/src/media/mp4_replay_feeder.cpp`
  - `edge/cpp/src/media/realtime_engine_cli.cpp`
  - `edge/cpp/tests/test_sliding_and_realtime.cpp`
  - `edge/cpp/CMakeLists.txt`（仅允许在末尾追加 WO-007 源文件、`edge_realtime_cli` 与 `test_sliding_and_realtime` 目标，**严禁破坏既有 Phase 2/3 测试**）
  - `docs/features/edge-cpp-engine/reports/EDGE_WO_007_REPORT.md`
  - **严禁触碰**：`edge/python_eval/`（由并行窗口 `EDGE-05` 独占）、`edge/scripts/`、`backend/`、`frontend/`、`models/`、`docs/features/edge-cpp-engine/SPEC.md`。

---

## 1. 业务目标
彻底打通 Phase 2（真实哨声检测）与 Phase 3（GOP 环形缓存 + 异步无损 Remux），消除 10 秒整窗等待延迟：
1. 实现基于静态 `[1, 1, 128, 1000]` 模型的**亚秒级高频滑窗检测器**（默认 `hop_sec = 0.5s`），将端到端哨声触发延迟从 10 秒降至 **`< 1s`**，同时完全兼容 RK3588 静态 NPU；
2. 实现**真实比赛 MP4 同步回放喂流器**（零重编码解复用 H.264 Annex-B + 16kHz mono PCM16 音频），以统一单调时钟驱动实时管道；
3. 提供统一多模态守护 CLI `edge_realtime_cli`，直接对本机真实 WCBA 比赛录像跑通「实时音频流 → C++ Mel → ONNX 滑窗推理 → 真实哨声 Trigger → GOP 环缓 → 零重编码切出 `[T-5s, T+5s]` 真实比赛片段」。

---

## 2. 冻结契约与实现要求（详见 `docs/features/edge-cpp-engine/SPEC.md` 第 7.1、7.2 节）

### 2.1 亚秒级静态滑窗检测器（`edge::SlidingWindowDetector`）
- `struct SlidingDetectorConfig`：
  - `double hop_sec = 0.5;`（对应 50 Mel 帧、12~13 个 40ms 输出帧，允许范围 `[0.2, 2.0]`）
  - `FrontendGateConfig gate{};`
  - `TriggerFsmConfig fsm{};`
- 核心状态与零热路径分配：
  - 构造期预分配 1000 帧环形 Mel 缓冲（`1000 * 128` 帧主序 + `128 * 1000` `B1FT` 推理输入缓冲 + `250` logits 输出缓冲）；初期不足 1000 帧时左侧用静音 LogMel 值 `(log(1e-7) + 4.5) / 5.0` 补齐；
  - `PushAudio(const float* pcm, size_t n, int64_t chunk_start_monotonic_ns, std::vector<TriggerEvent>& out_events)`：
    - 逐帧送入 `FrontendGate` 与 `StreamingMelExtractor::PushSamples`；
    - 每累积满 `hop_frames = round(hop_sec * 100)` 帧新 Mel：
      - 若该 hop 内所有帧均被门控静音且状态机未激活，则**跳过模型推理**（递增跳过计数），仅推进时间轴；
      - 否则组装最近 1000 帧 `B1FT` 送入 `IInferenceEngine::Infer`，**仅提取对应新到达时间区间 `[prev_scored_sec, current_sec]` 的末尾帧概率**送入 `HysteresisTriggerFsm::Update`，记录每次推理耗时与事件触发延迟 `trigger_latency_ms`。
  - `Flush(std::vector<TriggerEvent>& out_events)` 排出末尾待闭合事件。

### 2.2 真实比赛 MP4 同步喂流器（`edge::media::Mp4ReplayFeeder`）
- 给定输入 `.mp4` 路径与临时工作目录（绝不污染原录像目录）：
  - 调用 `ffmpeg`（支持 `--ffmpeg-path`）将原视频零重编码提取为 Annex-B H.264 裸流（`-c:v copy -bsf:v h264_mp4toannexb`），并将音轨解码为 16kHz mono PCM16 WAV（同时用 `ffprobe` 读取真实 FPS 与宽高）；
  - 按时间戳交替/同步产生视频 `EncodedPacket` 与音频帧块（支持 `realtime_pacing=true/false`，默认全速用于自动化测试，开启时按真实节拍推流以测真实端到端触发延迟）。

### 2.3 统一多模态实时 CLI（`edge_realtime_cli`）
- 参数：`--mp4 <path>`（必填）、`--model <frame_mn10_mel.onnx>`、`--backend onnx|mock`、`--hop-sec 0.5`、`--gate on|off`、`--onset 0.50`、`--offset 0.25`、`--pre-sec 5.0`、`--post-sec 5.0`、`--realtime`（可选节拍开关）、`--ffmpeg-path <path>`、`--out-dir <dir>`。
- 串联：`Mp4ReplayFeeder` → 视频进 `GopRingBuffer` + 音频进 `AudioPacketRingBuffer` & `SlidingWindowDetector` → 真实检出 `TriggerEvent` 后等待 `post_sec` 缓冲就绪（或录像末尾自动触发对齐）→ `MonotonicEventAligner` → `AsyncEventRecorder` 零重编码写出 `[T-5s, T+5s]` `.mp4` + `.json`。
- 结束时打印并写出 `summary.json`（含 `detected_triggers`、`completed_clips`、`dropped_clips`、`trigger_latency_mean_ms`、`trigger_latency_p95_ms`、`remux_p95_ms`、`infer_count`、`gate_skip_ratio`、`rtf`、`rss_peak_kb`）。

---

## 3. 测试与交付门槛
1. **`test_sliding_and_realtime.cpp`**：
   - 验证 `SlidingWindowDetector` 以 `hop_sec=0.5` 推入 Golden `tone_3200hz_noisy/pcm.wav`（Mock 与 ONNX 双测）：
     - 静音段 `silence` 门控跳过率 `100%`（0 次推理）；
     - 含哨声段检出有效事件，且无重复触发同一哨声；
     - 在模拟实时节拍下，触发延迟 `< 1000 ms`。
   - 验证 `edge_realtime_cli` 对本机真实比赛录像 `比赛数据/2026-12-18_WCBA_山西VS山东_01/原始素材/2026-12-18_WCBA_山西VS山东_视频1.mp4`（含已标注 `21.08s` 哨声）端到端实跑：
     - 成功检出 `~21s` 附近真实哨声并异步落盘真实比赛 `.mp4` + `.json`；
     - `ffprobe` 验证切出的比赛片段为原视频编码（零重编码）且可正常播放/解码。
2. **全量回归**：使用本机 CLion CMake/Ninja/MinGW + Phase 2 GTest/ORT 临时缓存构建，运行 `ctest --output-on-failure` 全部通过（Phase 2 + Phase 3 + Phase 4 零失败），构建与输出目录均放在仓库外 `$env:TEMP`。
3. **交付报告**：写入 `docs/features/edge-cpp-engine/reports/EDGE_WO_007_REPORT.md`，附真实 WCBA 比赛实跑检出时间戳、触发延迟、Remux P95、RTF 与 `ffprobe` 校验结果，末尾附交接卡片。
