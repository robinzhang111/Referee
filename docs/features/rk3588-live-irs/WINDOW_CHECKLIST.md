# RK3588 实时 IRS 特性窗口清单（`feat/rk3588-live-irs`）

> 规则：本特性下所有窗口共用 `feat/rk3588-live-irs` 分支与本机 `.venv` / `node_modules`，通过独占目录边界零冲突并行。

## 窗口分工总表

| 窗口编号与名称 | 平台 | 职责与独占写边界 | 当前状态 |
|---|---|---|---|
| **`IRS-00 \| RK3588实时IRS总控`** | Gemini | 特性架构、契约冻结、拆单验收、前端 `/irs` 极速大屏（独占 `frontend/`、`docs/features/rk3588-live-irs/`、`backend/app/live/contracts.py`） | `✅ 已验收` |
| **`IRS-01 \| 实时采集与环形缓存`** | Codex | 摄像头/麦克风接入（V4L2/DirectShow/RTSP/synthetic）、1s GOP 内存环形缓存、0.3s `-c copy` 瞬切与可选录整场（独占 `backend/app/live/capture*.py`, `ring_buffer.py`, `backend/tests/test_live_ring_buffer.py`） | `✅ 已验收` |
| **`IRS-02 \| 流式听哨与IRS推送API`** | Codex | 32kHz 实时滑窗哨声检测、3.5s 冷却防重、自动入库 `clips` 及 `/api/live/*` 控制与 SSE 推送（独占 `backend/app/live/stream_whistle.py`, `service.py`, `backend/app/api/live.py`, `schemas/live.py`, `router.py`, `main.py`, `backend/tests/test_live_irs_api.py`） | `✅ 已验收` |
| **`IRS-03 \| RK3588硬件适配与部署`** | Codex | Rockchip `h264_rkmpp` 硬编参数、`scripts/rk3588/` 一键安装、systemd 守护与 Chromium Kiosk 开机自启脚本（独占 `scripts/rk3588/**`, `backend/tests/test_rk3588_scripts.py`） | `✅ 已验收` |

## 特性工单进度（`docs/features/rk3588-live-irs/work-orders/`）

| 工单编号 | 承接窗口 | 目标 | 状态 |
|---|---|---|---|
| `IRS-WO-001` | `IRS-01` | 跨平台音视频采集与 1s 切片内存环形缓存引擎（支持模拟源离线单测） | `✅ 已验收` |
| `IRS-WO-002` | `IRS-02` | 流式哨声监听服务、瞬切入库与 `/api/live/*` SSE 推送接口 | `✅ 已验收` |
| `IRS-WO-003` | `IRS-00` | 前端 `/irs` 极速触控大屏、研判锁定防打断与 2x 局部放大 | `✅ 已验收` |
| `IRS-WO-004` | `IRS-03` | RK3588 ARM64 硬件编码适配、开机自启与现场自检脚本 | `✅ 已验收` |
