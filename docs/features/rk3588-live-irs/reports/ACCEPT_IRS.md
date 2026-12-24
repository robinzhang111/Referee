# RK3588 实时 IRS 特性整体验收报告（`ACCEPT_IRS`）

- **特性分支**：`feat/rk3588-live-irs`
- **验收窗口**：`[Gemini] IRS-00 | RK3588实时IRS总控`
- **验收结论**：✅ **软件与 Windows 端到端原型验收全部通过，可合并入 `main`；RK3588 实机硬件项按部署手册在板端复核**

---

## 1. 工单交付与边界核验

| 工单 | 窗口 | 交付物摘要 | 独占边界核验 | 状态 |
|---|---|---|---|---|
| `IRS-WO-001` | `IRS-01` | `backend/app/live/capture.py`, `capture_devices.py`, `ring_buffer.py`, `test_live_ring_buffer.py` | 零越界 | ✅ 已验收 |
| `IRS-WO-002` | `IRS-02` | `backend/app/live/stream_whistle.py`, `service.py`, `schemas/live.py`, `api/live.py`, `router.py`, `main.py`, `test_live_irs_api.py` | 零越界 | ✅ 已验收 |
| `IRS-WO-003` | `IRS-00` | `frontend/src/pages/IrsPage.tsx`, `api/live.ts`, `types/api.ts`, `App.tsx`, `Layout.tsx`, `styles.css`, `irs.test.tsx` | 零越界 | ✅ 已验收 |
| `IRS-WO-004` | `IRS-03` | `scripts/rk3588/*`（`install_rk3588.sh`, `referee-irs.service.template`, `kiosk_launch.sh`, `referee-irs-kiosk.desktop.template`, `doctor_rk3588.py`, `README.md`, `.gitattributes`）与 `test_rk3588_scripts.py` | 零越界 | ✅ 已验收 |

---

## 2. 自动化测试与构建门禁

| 校验项 | 执行结果 |
|---|---|
| 后端 `test_live_ring_buffer.py` + `test_live_irs_api.py` | **14 passed, 0 failed, 0 skipped** |
| 后端 `test_rk3588_scripts.py`（含 Bash 语法与 LF 校验） | **7 passed, 0 failed, 0 skipped** |
| 后端历史全量回归（`IRS-02` UTF-8 模式实测） | **565 passed, 0 failed, 0 skipped** |
| 跨平台现场自检 `scripts/rk3588/doctor_rk3588.py --json` | 退出码 `0`，正常识别 `ffmpeg`、`ffprobe` 与 `models/finetuned/frame_mn10.onnx` |
| 前端 `npx tsc --noEmit` | 零类型错误 |
| 前端 `npx vitest run` | **10 test files / 62 passed, 0 failed**（含 `/irs` 实时回放与研判锁定防打断测试） |
| 前端 `npm run build` | 构建通过（产出 `frontend/dist`） |

---

## 3. 已知边界与板端现场验收清单

- Windows 环境下已跑通合成源实时采集、1s GOP 环形缓存、FrameMN10 + 物理窄带听哨、100~330ms `-c copy` 瞬切入库、误报一键删留存难负样本 WAV 及 `/irs` 触控大屏全流程。
- RK3588 实机待在板端按 `scripts/rk3588/README.md` 完成：UVC 摄像头 + USB/ALSA 麦克风实采、`h264_rkmpp` 硬编、systemd + Chromium Kiosk 通电自启 `/irs` 及整场录像停机封口复核。
