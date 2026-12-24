# 工单 IRS-WO-001：跨平台音视频采集与 1s 切片内存环形缓存引擎

- **所属特性**：`feat/rk3588-live-irs`
- **承接窗口**：`IRS-01 | 实时采集与环形缓存`（Codex）
- **前置依赖**：`backend/app/live/contracts.py`（已由 `IRS-00` 冻结，只读）

---

## 1. 目标

实现跨平台实时音视频采集与 1 秒 GOP 内存环形缓存引擎，确保：
1. 支持 **Windows DirectShow**、**Linux V4L2/ALSA**、**RTSP/本地文件**，以及 **确定性离线合成源（`synthetic`）**，使无硬件摄像头环境下也能 100% 跑通实时环形缓存与瞬切；
2. 以 `segment_duration_sec=1.0`（每秒强制 IDR 关键帧）切分 `.ts` 或分片 `.mp4` 写入内存环形目录（Linux 优先 `/dev/shm`，Windows 使用 `tempfile` 临时目录），自动淘汰超过 `ring_buffer_sec=60.0` 的旧切片；
3. 支持 `cut_instant_clip(start_mono_sec, end_mono_sec, output_path)`：使用 `ffmpeg -c copy` 零重编码合并命中时间窗口的切片，典型耗时 `< 0.5s`；
4. 同步提取单声道 `float32` PCM 音频流（`audio_sample_rate`，默认 `32000Hz`），通过 `on_audio(AudioChunk)` 回调实时喂给 `IRS-02`；
5. 支持可选 `record_full_match=True` 时同步落盘整场录像（如 tee 或独立 muxer）。

---

## 2. 独占写边界（严禁越界修改）

仅允许新建/修改以下文件：
- `backend/app/live/capture.py`
- `backend/app/live/capture_devices.py`
- `backend/app/live/ring_buffer.py`
- `backend/tests/test_live_ring_buffer.py`

> **严禁修改**：`backend/app/live/contracts.py`、`backend/app/live/__init__.py`、`backend/app/api/*`、`backend/app/main.py`、`frontend/**`、`docs/features/rk3588-live-irs/SPEC.md` 等边界外文件。

---

## 3. 详细技术要求

1. **`backend/app/live/capture_devices.py`**：
   - 实现 `list_live_devices() -> dict`：返回 `{"video_devices": [...], "audio_devices": [...], "supports_rkmpp": bool}`。
   - 在 Windows 通过 `ffmpeg -list_devices true -f dshow -i dummy` 解析（容错：ffmpeg 不可用或无设备时返回空列表不抛异常）；Linux 探测 `/dev/video*` 与 `arecord -l`；检测 `ffmpeg -encoders` 是否含 `h264_rkmpp`。
   - 始终在设备列表或逻辑上支持 `"synthetic"` 离线合成源。
2. **`backend/app/live/ring_buffer.py`**：
   - 实现 `RingBufferEngine`（满足 `contracts.RingBufferProtocol`）：
     - 线程安全管理 `collections.deque[RingSegment]`；
     - 写入新切片时自动清理超出 `ring_buffer_sec` 的过期切片文件；
     - `cut_instant_clip(start_mono_sec, end_mono_sec, output_path)`：筛选 `[start_mono_sec, end_mono_sec]` 重叠的 `RingSegment`，生成临时 concat 列表并调用 `ffmpeg -f concat -safe 0 -i ... -c copy -movflags +faststart <output_path>`（Windows 下复用 `app.media.ffmpeg_utils` 隐藏窗口执行，原子写入目标路径）；若请求区间尚无切片则抛出明确的 `RuntimeError`/`ValueError`。
3. **`backend/app/live/capture.py`**：
   - 实现 `LiveCaptureSession(config: CaptureConfig)`，内部驱动 `RingBufferEngine`：
     - `synthetic` 模式：用 Python/FFmpeg 生成带时间戳叠字画面与可控音频流（支持测试注入周期性 4kHz 哨声脉冲或静音），不依赖真实摄像头/声卡；
     - `dshow` / `v4l2` / `rtsp` / `file` 模式：组装对应 FFmpeg 输入参数，编码器 `auto` 时优先探测 `h264_rkmpp`（Linux）否则回退 `libx264`（`-preset ultrafast -tune zerolatency -g <fps> -keyint_min <fps>`），输出 1s 切片到环形目录，同时通过独立管道/stdout 输出 `s16le` / `f32le` 音频流转为 `AudioChunk` 回调。
     - `stop()` 必须干净终止子进程、回收临时环形目录（但保留 `record_full_match` 输出文件）。

---

## 4. 验收标准与交付要求

1. **测试隔离**：`backend/tests/test_live_ring_buffer.py` 必须使用 `tmp_path`，不得污染 `data/`。
2. **必测场景**：
   - 环形缓存 60s（或测试传入的 `ring_buffer_sec=4.0`）自动淘汰旧切片；
   - `synthetic` 源启动采集至少产生 3 个切片并收到 `AudioChunk` 回调；
   - `cut_instant_clip` 零重编码拼出有效可播 `.mp4`（`ffprobe` 可验证视频流与时长）。
3. **交付门禁**：在 `.venv` 中运行 `pytest backend/tests/test_live_ring_buffer.py` 全绿；将精简交付报告写入 `docs/features/rk3588-live-irs/reports/IRS_WO_001_REPORT.md`。
