# EDGE-WO-005：VideoSource/MPP 抽象、GOP 关键帧压缩环形缓存与单调时钟对齐

- **所属分支**：`feat/edge-cpp-engine`
- **承接窗口**：Codex `EDGE-03 | Phase3音视频回溯与上板`
- **前置资产**：Phase 2 `edge_audio_core` 与 `edge::TriggerEvent` 已验收通过（见 `edge/cpp/include/edge/trigger_fsm.hpp`）。
- **独占写边界**：
  - `edge/cpp/include/edge/media/video_source.hpp`
  - `edge/cpp/include/edge/media/gop_ring_buffer.hpp`
  - `edge/cpp/include/edge/media/monotonic_aligner.hpp`
  - `edge/cpp/src/media/mock_h264_source.cpp`
  - `edge/cpp/src/media/mpp_video_source.cpp`
  - `edge/cpp/src/media/gop_ring_buffer.cpp`
  - `edge/cpp/src/media/monotonic_aligner.cpp`
  - `edge/cpp/tests/test_media_gop_and_sync.cpp`
  - `edge/cpp/CMakeLists.txt`（仅允许在末尾追加 Phase 3 `edge_media_core` 静态库、可选 `EDGE_ENABLE_MPP` 开关与 `test_media_gop_and_sync` 测试目标，**严禁修改或破坏既有 Phase 2 目标与测试**）
  - `docs/features/edge-cpp-engine/reports/EDGE_WO_005_REPORT.md`
  - **严禁触碰**：`backend/`、`frontend/`、`edge/python_eval/`、`edge/cpp/src/{audio,dsp,inference,app}/`、`models/`、`docs/features/edge-cpp-engine/SPEC.md`。

---

## 1. 业务目标
构建多模态事件回溯的内存与时钟底座：实现硬件无关的视频压缩流抽象（宿主机模拟 H.264 + RK3588 MPP 硬编码占位/对接）、严格按 IDR/GOP 边界淘汰且内存可控在 `~10 MB` 量级的压缩环形缓存，以及以单调时钟 `monotonic_ns` 为基准的音视频窗口对齐器。

---

## 2. 冻结契约与实现要求（详见 `docs/features/edge-cpp-engine/SPEC.md` 第 6 节）

### 2.1 `IVideoSource` 与 `MockH264VideoSource` / `MppVideoSource`
- 实现 `SPEC.md` 6.2 `edge::media::EncodedPacket` 与 `IVideoSource` 纯虚接口（**禁止缓存未压缩 YUV 裸帧**）。
- `MockH264VideoSource`：
  - 支持两种输入模式：① 读取本地 Annex-B `.h264` 裸流文件按 NAL 起始码拆分出 IDR/P 包；② 内置合成模式（无外部文件依赖）：生成合法最小 Annex-B H.264 比特流（SPS + PPS + IDR 关键帧 + 非 IDR P 帧，支持配置 `fps=30`、`gop_size=30`、每包目标字节数用于压测 10 MB 内存预算，以及单调时间戳 `monotonic_ns` 推进）。
- `MppVideoSource`：以 `#ifdef EDGE_ENABLE_MPP` 包裹 RK3588 `librockchip_mpp` 初始化与编码包拉取逻辑，宿主机 `BUILD_TARGET=HOST` 下编译零依赖报错。

### 2.2 GOP 关键帧对齐压缩环形缓存（`GopRingBuffer`）
- 实现 `SPEC.md` 6.2 `GopRingBuffer`（线程安全，使用细粒度 `std::mutex` 保护快照提取与推入，避免拷贝期间长时间阻塞）：
  - `GopRingConfig { double retention_sec = 10.0; size_t max_bytes = 12 * 1024 * 1024; }`；
  - `Push(EncodedPacket pkt)`：
    - 忽略尚未收到首个 IDR 关键帧之前的孤立非关键帧；
    - 当总时长超过 `retention_sec` 或总字节数超过 `max_bytes` 时，**必须整组淘汰最旧的一个完整 GOP**（保留至少 1 个最新完整 GOP 或当前活跃 GOP），确保队列头部永远满足 `front().is_keyframe == true`；
  - `ExtractWindow(int64_t start_monotonic_ns, int64_t end_monotonic_ns, std::vector<EncodedPacket>& out) const -> bool`：
    - 找到 `monotonic_ns <= start_monotonic_ns` 的最近一个 IDR 关键帧（若无则取缓冲内最早的 IDR 关键帧），拷贝直至 `monotonic_ns <= end_monotonic_ns` 的所有包，保证 `out.front().is_keyframe == true`；
  - 统计接口：`CurrentBytes()`, `GopCount()`, `PacketCount()`, `SpanSec()`, `DroppedGops()`。

### 2.3 单调时钟对齐器（`MonotonicEventAligner`）
- 持有视频 `GopRingBuffer` 与音频压缩/PCM 包环形缓存（`AudioPacketRingBuffer`，同样以 `monotonic_ns` 打标，保留 `retention_sec` 秒）。
- `AlignForTrigger(const edge::TriggerEvent& trigger, double pre_sec, double post_sec, AlignedClipSnapshot& out) const -> bool`：
  - 目标窗口 `[T - pre_sec, T + post_sec]`（其中 `T = trigger.trigger_monotonic_ns`）；
  - 视频向左对齐至最近 IDR 关键帧（记录 `idr_aligned_pre_sec = (T - video_first_ns) / 1e9`）；
  - 音频对齐至 `[video_first_ns, T + post_sec]`（或 `[T - pre_sec, T + post_sec]`），计算并输出 `av_skew_ms = (audio_first_ns - video_first_ns) / 1e6`。

---

## 3. 测试与交付门槛
1. **`test_media_gop_and_sync.cpp`**：
   - 验证 `MockH264VideoSource` 产出的 Annex-B SPS/PPS/IDR 与 P 帧结构、GOP 周期和单调时间戳；
   - 验证 `GopRingBuffer` 连续推入 30 秒高码率（如 8 Mbps）流时，内存峰值严格受 `max_bytes` 约束（`<= 12 MB`）、每次淘汰均整组移除 GOP、任意时刻队列首包必为 `is_keyframe == true`；
   - 验证 `ExtractWindow` 对齐到最近 IDR 关键帧且不丢失目标区间内包；
   - 验证 `MonotonicEventAligner` 消费 `edge::TriggerEvent` 后正确计算 `idr_aligned_pre_sec` 与 `av_skew_ms`（模拟音视频时钟偏移场景）。
2. **编译与回归**：
   - 使用与 Phase 2 相同的本机 CLion CMake/Ninja/MinGW 工具链（或宿主机可用 C++17 工具链）在仓库外临时目录构建 `BUILD_TARGET=HOST`，运行 `ctest --output-on-failure` 确保 Phase 2 既有测试 + Phase 3 新增测试 100% 通过。
3. **交付报告**：写入 `docs/features/edge-cpp-engine/reports/EDGE_WO_005_REPORT.md`，附测试输出与内存/GOP 压测数据，并在末尾附交接卡片。
