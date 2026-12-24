# IRS-WO-001 交付报告

## 改动文件

- `backend/app/live/capture.py` 实现 FFmpeg 采集、单声道 float32 PCM 回调、确定性合成源和可选整场归档。
- `backend/app/live/capture_devices.py` 实现 DirectShow、V4L2、ALSA 枚举和 `h264_rkmpp` 探测。
- `backend/app/live/ring_buffer.py` 实现已封口 GOP 的线程安全索引、过期清理和原子瞬切。
- `backend/tests/test_live_ring_buffer.py` 覆盖 4 秒淘汰、静音和 4 kHz 哨声、关键帧与分片、整场封口、无音轨文件、设备参数及瞬切失败时的目标保护。测试媒体均写入 `tmp_path`。
- `docs/features/rk3588-live-irs/reports/IRS_WO_001_REPORT.md` 记录本次交付。

## 执行命令与结果

- `git branch --show-current` 返回 `feat/rk3588-live-irs`。
- `& backend/.venv/Scripts/python.exe -VV` 返回 Python 3.14.3。运行 `ffmpeg -version` 和 `ffprobe -version`，两者均为 9.0.2。
- `& backend/.venv/Scripts/python.exe -B -m pytest -c backend/pyproject.toml -p no:cacheprovider backend/tests/test_live_ring_buffer.py -rP`，最终 **9 passed，0 失败，0 跳过**，耗时 28.30 秒。
- Windows 上使用 `libx264` 采集 720p30 合成源，对同一批 18 个 GOP 连续执行三次 `ffmpeg -c copy`，耗时 **316.9、330.8、413.7 ms**，中位数 **330.8 ms**。`ffprobe` 测得输出时长 **18.048 秒**。三次均达到工单的典型 **<500 ms** 指标，均高于 **300 ms** 目标。

## 已知边界与差异

- 环形缓存使用独立封口的分片 MP4。瞬切按重叠的完整 GOP 导出，返回实际覆盖的边界。最新未封口 GOP 需等待后才能进入索引。
- PCM 与切片使用同一单调时间锚点。锚点由首批 PCM 到达估算，设备和 FFmpeg 启动缓冲会影响它与墙钟的对齐。
- `synthetic` 默认静音，设置 `synthetic_whistle_period_sec` 后生成周期性 120 ms 哨声。合成画面时间戳依赖 FFmpeg 的 `drawtext`。RTSP 使用流内音轨。无音轨的本地文件可在视频时长可探测时补静音。
- 整场归档需要指定带容器扩展名的 `full_match_output_path`，在 FFmpeg 正常封口后发布。进程被强制终止时无法保证归档可用。

## 遗留阻塞项

- 离线测试门禁已通过。真实 Windows DirectShow、Linux V4L2/ALSA、RTSP 及 RK3588 `h264_rkmpp` 仍待实机验收。目标硬件上的 1080p60 同步、连续采集和 300 ms 瞬切性能待测。
