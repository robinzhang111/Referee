# EDGE-WO-006：异步 `libavformat` 无损 MP4/JSON 落盘、误报回流与 24h 拷机部署脚本

- **所属分支**：`feat/edge-cpp-engine`
- **承接窗口**：Codex `EDGE-03 | Phase3音视频回溯与上板`
- **前置依赖**：依赖 `EDGE-WO-005` 的 `edge_media_core`（均在同一 `EDGE-03` 窗口内顺序完成）。
- **独占写边界**：
  - `edge/cpp/include/edge/media/event_recorder.hpp`
  - `edge/cpp/src/media/event_recorder.cpp`
  - `edge/cpp/src/media/remuxer_avformat.cpp`
  - `edge/cpp/src/media/remuxer_ffmpeg_cli.cpp`
  - `edge/cpp/src/media/multimodal_cli.cpp`
  - `edge/cpp/tests/test_media_recorder_and_remux.cpp`
  - `edge/cpp/CMakeLists.txt`（追加 WO-006 目标、`EDGE_ENABLE_AVFORMAT` 探测与 `edge_multimodal_cli`、`test_media_recorder_and_remux`）
  - `edge/scripts/backflow_event.py`
  - `edge/scripts/deploy_rk3588.sh`
  - `edge/scripts/soak_test.py`
  - `edge/scripts/tests/test_phase3_scripts.py`
  - `docs/features/edge-cpp-engine/reports/EDGE_WO_006_REPORT.md`
  - **严禁触碰**：`backend/`、`frontend/`、`edge/python_eval/`、`edge/cpp/src/{audio,dsp,inference,app}/`、`models/`、`docs/features/edge-cpp-engine/SPEC.md`。

---

## 1. 业务目标
完成 Phase 3 端到端闭环：
1. 实现后台异步落盘线程与零重编码无损 Remux（原生 `libavformat` C API + 宿主机 `ffmpeg -c copy` 降级后端），百毫秒级生成 `[T-5s, T+5s]` `.mp4` 与 `.json` 事件包；
2. 提供端到端多模态回溯 CLI `edge_multimodal_cli`（串联音频 Trigger + 视频 GOP 缓存 + 异步落盘）；
3. 实现误报事件回流脚本 `backflow_event.py`（闭合「Phase 3 → Phase 1」飞轮）、RK3588 一键部署脚本 `deploy_rk3588.sh` 及 24 小时拷机压测脚本 `soak_test.py`。

---

## 2. 冻结契约与实现要求（详见 `docs/features/edge-cpp-engine/SPEC.md` 第 6 节）

### 2.1 零重编码无损 Remuxer 与异步落盘（`event_recorder.hpp/.cpp`）
- `class IMp4Remuxer`：`Remux(const AlignedClipSnapshot& snapshot, const std::string& out_mp4_path, double* out_elapsed_ms, std::string* out_error) -> bool`, `BackendName() -> const char*`。
- 双后端实现：
  - `AvFormatRemuxer`（`#ifdef EDGE_ENABLE_AVFORMAT`）：CMake 自动探测 `libavformat`/`libavcodec`/`libavutil`；使用原生 C API 零重编码封装视频 H.264 轨与音频轨至 `.mp4`（`av_interleaved_write_frame`），支持 `faststart`（`movflags=+faststart`）。
  - `FfmpegCliRemuxer`（宿主机兜底，始终可编译）：将快照 H.264 Annex-B 与 PCM16 写入临时管道/文件，调用本机 `ffmpeg -c:v copy` 零重编码封装 `.mp4`（仅音频封装为 AAC/PCM-in-MOV-or-MP4，视频流严格 `-c:v copy` 零重编码），并清理临时文件。
- `AsyncEventRecorder`：
  - 内部维护有界请求队列（默认容量 `max_queue_size = 16`）和独立消费者线程 `worker_`；
  - `Enqueue(ClipRequest req, AlignedClipSnapshot snapshot) -> bool`：非阻塞投递，队列满时递增 `DroppedEvents()` 并立即返回 `false`（绝不阻塞实时主线程）；
  - 后台线程完成 Remux 后原子写出 `<event_id>.json`（遵循 `SPEC.md` 6.2 全部元数据字段），统计 `CompletedEvents()`、`FailedEvents()`、`MeanRemuxMs()`、`P95RemuxMs()`；
  - 析构或 `Stop(bool drain = true)` 时优雅排空队列并 `join()` 线程，零资源泄漏。

### 2.2 多模态回溯演示与拷机 CLI（`edge_multimodal_cli`）
- 参数：`--out-dir <dir>`、`--duration-sec <N>`（模拟流时长，默认 `15`）、`--trigger-interval-sec <S>`（周期模拟触发，默认 `5.0`）、`--gop-max-mb <M>`（默认 `12`）、`--ffmpeg-path <path>`（默认 `ffmpeg`）。
- 实跑产生真实的 `.mp4` + `.json` 事件包，并在结束时输出 JSON 汇总（含 `rss_start_kb`, `rss_end_kb`, `enqueued`, `completed`, `dropped`, `remux_p95_ms`, `gop_peak_bytes`）。

### 2.3 难例回流、RK3588 部署与 24h 拷机脚本（`edge/scripts/`）
- `edge/scripts/backflow_event.py`：
  - CLI：`python edge/scripts/backflow_event.py --events-dir <dir> --output-dir <out_dir> [--event-ids id1 id2] [--dedup-sec 0.5]`
  - 读取事件 `.json` 与 `.mp4`（支持指定 `--event-ids` 或扫描目录下全部事件），使用 `ffmpeg` 抽取 16kHz mono PCM16 WAV 至 `<out_dir>/clips/<event_id>.wav`，写出 `<out_dir>/hard_negatives.csv`（含 `hard_negative_time_sec,source_audio,peak_prob,event_id,clip_path`，按时间升序去重，直接兼容 Phase 1 与 `training/whistle_3090/dataset.py`）。
- `edge/scripts/deploy_rk3588.sh`：
  - 检查 `cmake`、`g++`/`aarch64-linux-gnu-g++`、`librknnrt`、`librockchip_mpp`、`libavformat`、`libasound`，支持 `--check-only` 与实际 `-DBUILD_TARGET=RK3588` 编译和启动示例。
- `edge/scripts/soak_test.py`：
  - CLI：`python edge/scripts/soak_test.py --cli-path <edge_multimodal_cli> --duration-sec <N> --trigger-interval-sec <S> --output-dir <dir>`
  - 启动 `edge_multimodal_cli` 运行指定时长（Host 烟测可设 `10s`，板端拷机可设 `86400s`），监控 RSS 内存增长、校验零丢事件、验证落盘 `.mp4` 非空与 `.json` schema 完整，输出 `soak_report.json` 与 `soak_report.md`。

---

## 3. 测试与交付门槛
1. **C++ GTest（`test_media_recorder_and_remux.cpp`）**：
   - 验证 `AsyncEventRecorder` 有界队列背压（满队列非阻塞丢弃计数）、并发多事件异步落盘、优雅 `Stop(drain=true)` 零丢事件；
   - 使用 `FfmpegCliRemuxer`（或 `AvFormatRemuxer`）实跑真实 `.mp4` + `.json` 生成，断言 `.mp4` 非空、`.json` 包含全部契约字段、且可被 `ffprobe` 解析出 H.264 视频流（零重编码）。
2. **Python 脚本隔离测试（`edge/scripts/tests/test_phase3_scripts.py`）**：
   - 使用 `backend/.venv/Scripts/python.exe -m pytest edge/scripts/tests -v` 验证 `backflow_event.py`（真实读取生成事件包抽取 WAV 并生成兼容 `training/whistle_3090/dataset.py` 的 `hard_negatives.csv` + 去重）与 `soak_test.py` 短时烟测闭环。
3. **全量编译与回归**：
   - C++：`ctest --output-on-failure`（Phase 2 + Phase 3 全部测试 100% 通过）；
   - Python：`backend/.venv/Scripts/python.exe -m pytest edge/python_eval/tests edge/scripts/tests -q` 全绿。
4. **交付报告**：写入 `docs/features/edge-cpp-engine/reports/EDGE_WO_006_REPORT.md`，贴出实测 Remux 耗时（ms）、`ffprobe` 验证结果、短时拷机 RSS/丢事件报告与难例回流 CSV 样例，并在末尾附交接卡片。
