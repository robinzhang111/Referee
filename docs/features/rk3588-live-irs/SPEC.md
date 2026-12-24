# RK3588 场边实时 IRS（即时回放 / 主教练挑战）与现场教学一体机规格书

- **所属分支**：`feat/rk3588-live-irs`
- **特性总控窗口**：`[Gemini] IRS-00 | RK3588实时IRS总控`
- **前置基线**：`v2.0.0`（`main` M1–M11 成品）

---

## 1. 目标与核心场景

在 **RK3588 开发板（Ubuntu/Debian ARM64）** 上外接 **1 路高清摄像头（如影石 Insta360 Ace Pro 2 UVC 模式 / USB 3.0 1080p@60fps 摄像头）+ 1 路独立 USB/无线领夹麦克风 + 1 块便携触摸屏**，打造场边实时 IRS 与教学一体机：
1. **环形缓存实时录制**：以 1 秒关键帧切片在内存盘（Linux `/dev/shm`、Windows 临时目录）维护最近 60 秒循环缓冲，不反复擦写硬盘；支持可选勾选「同时录整场」归档。
2. **实时流式听哨**：复用本仓库 `models/frame_mn10.onnx` + 物理窄带混合检测，直接跑 ARM64 CPU（每 0.5s 滑窗，无需转 RKNN），内置 `3.5s` 冷却防抖避免连哨重复弹窗。
3. **吹哨 3 秒内 0.3 秒零重编码瞬切**：检测到哨声 $t_0$ 后等满 $t_0 + 3\text{s}$，用 `ffmpeg -c copy` 毫秒级拼出 `[t_0 - 15s, t_0 + 3s]` 切片，静默写入现有 SQLite `clips` 表并通过 SSE 推送大屏。
4. **极速 IRS 触控大屏（`/irs` 路由）**：
   - 自动弹出最新片段循环播放；
   - 底部大号触控操作：`0.25x / 0.5x / 1.0x`、上一帧/下一帧、`2x` 局部放大、上一声/下一声哨、误报一键删（保留难负样本）；
   - **研判锁定防打断**：裁判/教练手动操作进度条、慢放或放大后自动锁定当前画面，新哨声仅后台入库不强行切屏；点「返回实时监控」后恢复自动弹窗。

---

## 2. 分阶段落地节奏

1. **Phase 1（Windows + 影石/USB 摄像头原型先行）**：在 Windows 笔记本上先把实时采集、环形缓存、流式听哨、0.3s 瞬切与 `/irs` 大屏端到端跑顺（软件 `libx264` 编码 + 模拟/真实 UVC 采集）。
2. **Phase 2（RK3588 ARM64 硬件部署）**：切换到 Rockchip `h264_rkmpp` 硬件编码、`/dev/shm` 内存环形盘、ALSA 音频采集与开机自动 Chromium Kiosk 全屏脚本。

---

## 3. 冻结模块契约（`backend/app/live/contracts.py`）

`IRS-01`（采集与环形缓存）与 `IRS-02`（流式听哨与服务编排）共同只读引用 `backend/app/live/contracts.py`：
- `CaptureSourceMode = "synthetic" | "dshow" | "v4l2" | "rtsp" | "file"`
- `VideoEncoderKind = "auto" | "libx264" | "h264_rkmpp"`
- `LiveSessionState = "idle" | "starting" | "running" | "stopping" | "error"`
- `CaptureConfig`：分辨率/帧率、`audio_sample_rate`（默认 `32000`）、`segment_duration_sec=1.0`、`ring_buffer_sec=60.0`、`pre_roll_sec=15.0`、`post_roll_sec=3.0`、`record_full_match` 等。
- `RingBufferProtocol`：`start(on_audio)`、`stop()`、`is_running`、`current_mono_sec()`、`buffered_duration_sec()`、`snapshot_segments()`、`cut_instant_clip(start_mono_sec, end_mono_sec, output_path)`。

---

## 4. 冻结数据库与存储映射

不破坏 `v2.0.0` 既有 SQLite 表结构：
1. **实时会话绑定 `Match` + `MediaFile`**：
   - `POST /api/live/start` 若未传入 `match_id`，自动创建当日实时场次（`event_name="现场实时 IRS"`，`home_team="实时主队"`，`away_team="实时客队"`）；
   - 同时创建或复用一条实时源 `MediaFile`（`media_type="video"`，`source_mode="linked"`，`display_name="实时采集流"`），作为实时 `WhistleEvent` 与 `Clip` 的 `media_id` 宿主。
2. **瞬切入库**：
   - 哨声触发时写入 `WhistleEvent`（`source="auto"`，`start_source="fallback"`，`end_source="fallback"`，`status="clipped"`），同时写入 `Clip`（`status="ready"`，复用既有 `/api/clips/{id}/stream` 与 `/api/clips/{id}/thumbnail`）。
3. **误报一键删留难负样本**：
   - `POST /api/live/clips/{clip_id}/dismiss`：删除 `Clip` 行及其视频/缩略图文件，但**保留**关联 `WhistleEvent` 并将其 `status` 更新为 `"dismissed"`；同时将哨声前后窗口音频保存为 WAV 至 `settings.data_dir / "live_hard_negatives" / f"{clip_id}.wav"`，供后续微调训练复用。

---

## 5. 冻结前后端 HTTP & SSE 接口契约（`/api/live/*`）

### 5.1 REST 端点

| 方法与路径 | 请求体 | 响应体 | 说明 |
|---|---|---|---|
| `GET /api/live/status` | — | `LiveStatusOut` | 查询实时采集与听哨状态 |
| `GET /api/live/devices` | — | `LiveDevicesOut` | 枚举可用视频/音频输入设备及 `supports_rkmpp` |
| `POST /api/live/start` | `LiveStartIn` | `LiveStatusOut` | 启动实时采集、环形缓存与流式听哨 |
| `POST /api/live/stop` | — | `LiveStatusOut` | 停止实时会话并安全收尾（若开启整场录制则完成封口） |
| `POST /api/live/trigger` | `LiveTriggerIn` | `LiveClipOut` | 手动立即触发一次瞬切并入库 |
| `GET /api/live/clips` | `?match_id=...` | `LiveClipList` | 获取当前或指定场次的实时切片列表（按 `created_at` 倒序） |
| `POST /api/live/clips/{clip_id}/dismiss` | — | `LiveDismissOut` | 误报一键删并留存难负样本 |

### 5.2 核心 Schema 定义（JSON 字段名冻结）

- **`LiveStatusOut`**：
  `{ state, session_id, match_id, media_id, source_mode, encoder, record_full_match, buffered_sec, uptime_sec, clips_count, last_whistle_at, error_message }`
- **`LiveDevicesOut`**：
  `{ video_devices: [{ id, label, backend }], audio_devices: [{ id, label, backend }], supports_rkmpp: boolean }`
- **`LiveStartIn`**：
  `{ match_id?: string | null, source_mode?: "synthetic" | "dshow" | "v4l2" | "rtsp" | "file", video_device?: string, audio_device?: string, encoder?: "auto" | "libx264" | "h264_rkmpp", record_full_match?: boolean, pre_roll_sec?: number, post_roll_sec?: number, sensitivity?: "conservative" | "balanced" | "sensitive", cooldown_sec?: number }`
- **`LiveTriggerIn`**：
  `{ title?: string, pre_roll_sec?: number | null, post_roll_sec?: number | null }`
- **`LiveClipOut`**（兼容 `ClipWithReviewOut`，新增 3 个可选实时字段）：
  `{ id, match_id, media_id, whistle_event_id, title, start_sec, end_sec, status, created_at, filename, download_url, stream_url, thumbnail_url, review, whistle_time_sec: number | null, confidence: number | null, is_manual_trigger: boolean }`
- **`LiveClipList`**：
  `{ match_id: string | null, items: LiveClipOut[] }`
- **`LiveDismissOut`**：
  `{ clip_id: string, whistle_event_id: string | null, hard_negative_saved: boolean, hard_negative_path: string | null }`

### 5.3 SSE 事件流（`GET /api/live/events`）

`Content-Type: text/event-stream`，每条事件格式为标准 SSE `event: <type>\ndata: <json>\n\n`：
- `event: status` → `LiveStatusOut`
- `event: whistle_detected` → `{ session_id, event_id, whistle_time_sec, confidence, scheduled_cut_at }`
- `event: clip_ready` → `LiveClipOut`
- `event: clip_dismissed` → `LiveDismissOut`
- `event: heartbeat` → `{ ts: string }`（约每 15s 保活）
