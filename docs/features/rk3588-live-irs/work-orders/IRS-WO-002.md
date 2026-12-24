# 工单 IRS-WO-002：流式哨声监听服务、瞬切入库与 `/api/live/*` SSE 推送接口

- **所属特性**：`feat/rk3588-live-irs`
- **承接窗口**：`IRS-02 | 流式听哨与IRS推送API`（Codex）
- **前置依赖**：
  - `backend/app/live/contracts.py`（已由 `IRS-00` 冻结，只读）
  - 可选联调 `IRS-01` 的 `LiveCaptureSession` / `list_live_devices`（若并行开发时尚未就绪，通过依赖注入/工厂函数与 Fake `RingBufferProtocol` 完成单测，并在运行时延迟导入 `app.live.capture`）

---

## 1. 目标

实现实时流式哨声检测、$t_0 + 3\text{s}$ 延迟调度 0.3s 瞬切入库、误报一键删留存难负样本，以及 `/api/live/*` REST + SSE 推送接口，对接前端 `/irs` 极速触控大屏。

---

## 2. 独占写边界（严禁越界修改）

仅允许新建/修改以下文件：
- `backend/app/live/stream_whistle.py`
- `backend/app/live/service.py`
- `backend/app/schemas/live.py`
- `backend/app/api/live.py`
- `backend/app/api/router.py`（仅挂载 `live.router`）
- `backend/app/main.py`（仅在 `lifespan` 中初始化与优雅关闭 `live_service`）
- `backend/tests/test_live_irs_api.py`

> **严禁修改**：`backend/app/live/contracts.py`、`backend/app/live/capture*.py`、`backend/app/live/ring_buffer.py`、`frontend/**`、`docs/features/rk3588-live-irs/SPEC.md` 等边界外文件。

---

## 3. 详细技术要求

1. **流式哨声检测（`backend/app/live/stream_whistle.py`）**：
   - 复用仓库现有 `NarrowbandWhistleDetector` 与 `FrameMN10WhistleDetector`（优先加载 `models/finetuned/frame_mn10.onnx`，不存在则回退 `models/frame_mn10.onnx`；模型均缺失时优雅降级为纯物理窄带检测）。
   - 维护滑窗音频环形缓存（例如最近 20s `float32` PCM，用于滑窗推理与误报难负样本截取），每 `0.5s` 对最近 `2.0s` 窗口推理一次。
   - 内置 `cooldown_sec`（默认 `3.5s`）防抖冷却：同一波连哨在冷却期内不重复触发。
   - 提供可插拔的推理回调/策略，方便单元测试注入确定性哨声事件或合成 4kHz 音频验证。
2. **实时会话编排与入库（`backend/app/live/service.py`）**：
   - `LiveIrsService` 挂载到 `app.state.live_service`，并在 `main.py` `lifespan` 退出时调用 `shutdown()` 安全停机。
   - `start(db, payload)`：
     - 校验当前不处于 `running`/`starting` 状态（冲突返回 HTTP `409`）；
     - 绑定或自动创建当日 `Match`（`event_name="现场实时 IRS"`，`home_team="实时主队"`，`away_team="实时客队"`）及实时宿主 `MediaFile`（`media_type="video"`，`source_mode="linked"`）；
     - 启动 `RingBufferProtocol` 实例并订阅 `AudioChunk`。
   - **延迟瞬切与入库**：
     - 检测到哨声 $t_0$ 后，立即广播 SSE `whistle_detected`，并调度在 `t0 + post_roll_sec`（默认 `+3.0s`）执行 `cut_instant_clip(max(0, t0 - pre_roll_sec), t0 + post_roll_sec, dest_path)`；
     - 切片落盘到 `Match` 目录下的 `片段/` 子目录，提取首帧/中帧缩略图（复用 `app.media.extract_thumbnail`），写入 `WhistleEvent`（`status="clipped"`）与 `Clip`（`status="ready"`），并广播 SSE `clip_ready`。
   - **手动触发（`trigger`）**：立即切出 `[now - pre_roll_sec, now]` 片段入库并广播 `clip_ready`（`is_manual_trigger=True`）。
   - **误报一键删（`dismiss_clip`）**：
     - 校验 `Clip` 存在，删除 `Clip` 记录及其视频/缩略图文件；
     - 保留关联 `WhistleEvent` 并置 `status="dismissed"`；
     - 若内存音频缓存命中对应窗口（或从切片提取音频），保存 WAV 至 `settings.data_dir / "live_hard_negatives" / f"{clip_id}.wav"`；
     - 广播 SSE `clip_dismissed`。
3. **契约与路由（`backend/app/schemas/live.py`、`backend/app/api/live.py`）**：
   - 严格遵循 `docs/features/rk3588-live-irs/SPEC.md` 第 5 节冻结的所有端点路径、请求/响应字段名及 SSE 事件类型（`status` / `whistle_detected` / `clip_ready` / `clip_dismissed` / `heartbeat`）。

---

## 4. 验收标准与交付要求

1. **测试隔离**：`backend/tests/test_live_irs_api.py` 使用 `tmp_path` + `TestClient`，不得污染 `data/`。
2. **必测场景**：
   - `GET /api/live/status`、`GET /api/live/devices`；
   - 使用 Fake `RingBufferProtocol` 测试 `POST /api/live/start` → 模拟哨声/手动 `POST /api/live/trigger` → `GET /api/live/clips` 入库成功；
   - `POST /api/live/clips/{id}/dismiss` 验证 `Clip` 删除、`WhistleEvent.status == "dismissed"` 及难负样本 WAV 落盘；
   - SSE `GET /api/live/events` 能收到初始 `status` 与后续事件。
3. **交付门禁**：在 `.venv` 中运行 `pytest backend/tests/test_live_irs_api.py` 及既有后端全量 `pytest` 全绿；将精简交付报告写入 `docs/features/rk3588-live-irs/reports/IRS_WO_002_REPORT.md`。
