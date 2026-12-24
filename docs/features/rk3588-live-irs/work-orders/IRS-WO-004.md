# 工单 IRS-WO-004：RK3588 ARM64 硬件编码适配、开机自启与现场自检脚本

- **所属特性**：`feat/rk3588-live-irs`
- **承接窗口**：`IRS-03 | RK3588硬件适配与部署`（Codex）
- **前置依赖**：Wave 1（`IRS-WO-001` / `002` / `003`）已完成并在 Windows 端到端通过

---

## 1. 目标

面向 **RK3588 ARM64（Ubuntu / Debian）+ 影石 UVC 摄像头 + 独立 USB/无线领夹麦 + 便携触摸屏** 场边一体机，提供开箱即用的部署、硬件自检、systemd 守护与 Chromium Kiosk 开机自动全屏脚本，确保现场通电即进入 `/irs` 实时触控大屏。

---

## 2. 独占写边界（严禁越界修改）

仅允许新建/修改以下文件：
- `scripts/rk3588/**`（包含安装脚本、systemd 单元、Kiosk 启动脚本、现场自检脚本与部署手册）
- `backend/tests/test_rk3588_scripts.py`（验证脚本语法、模板占位符、`doctor_rk3588.py` 跨平台离线逻辑）

> **严禁修改**：`backend/app/**`、`frontend/**`、`docs/features/rk3588-live-irs/SPEC.md` 等边界外文件。

---

## 3. 详细技术要求

1. **`scripts/rk3588/install_rk3588.sh`**（Bash，`set -euo pipefail`）：
   - 检测 ARM64/Linux 环境、Python >= 3.11、FFmpeg（检查是否支持 `h264_rkmpp` 并给出 Rockchip ffmpeg-rockchip 安装指引）、`/dev/shm` 容量（建议 >= 512MB）；
   - 将当前用户加入 `video` / `audio` 组（如未加入则提示重新登录）；
   - 创建并安装 `backend/.venv` 依赖；支持 `--install-systemd` 参数渲染并安装 `referee-irs.service` 与桌面自启项 `referee-irs-kiosk.desktop`。
2. **`scripts/rk3588/referee-irs.service.template`**：
   - 使用明确占位符（`__REPO_DIR__`、`__USER__`、`__PORT__`），启动 `backend/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port __PORT__`；
   - 配置 `Restart=on-failure`、`RestartSec=3`、`TimeoutStopSec=15`，确保停机时触发 `lifespan` 优雅关闭实时采集与整场录像封口。
3. **`scripts/rk3588/kiosk_launch.sh` & `scripts/rk3588/referee-irs-kiosk.desktop.template`**：
   - 轮询 `http://127.0.0.1:${PORT}/api/health` 直到后端就绪（带超时提示）；
   - 启动 Chromium Kiosk 模式打开 `http://127.0.0.1:${PORT}/irs`（`--kiosk --noerrdialogs --disable-infobars --overscroll-history-navigation=0 --touch-events=enabled --autoplay-policy=no-user-gesture-required`）。
4. **`scripts/rk3588/doctor_rk3588.py`**：
   - 跨平台可运行（在 Windows 上也能以 `--json` 或普通模式优雅输出各项检查状态，不因缺少 Linux 设备崩溃）；
   - 检查项：① 平台/架构；② `ffmpeg`/`ffprobe` 与 `h264_rkmpp` 编码器可用性；③ V4L2 `/dev/video*` 与 ALSA 采集设备枚举（复用 `app.live.capture_devices.list_live_devices`）；④ `/dev/shm`（或临时盘）可用空间；⑤ `models/frame_mn10.onnx`（优先 `models/finetuned/frame_mn10.onnx`）存在性；⑥ 可选 `--smoke-cut` 执行一次 4 秒合成源环形缓存与 `-c copy` 瞬切耗时基准测试。
5. **`scripts/rk3588/README.md`**：
   - 简明场边部署与排障手册（含 UVC 摄像头 + USB 麦克风接线顺序、`/dev/shm` 扩容命令、一键安装与自检命令）。

---

## 4. 验收标准与交付要求

1. `backend/tests/test_rk3588_scripts.py` 使用 `tmp_path` 隔离测试：
   - 校验所有 `.sh` 文件无 CRLF 破坏性换行（使用 LF）、包含 `set -euo pipefail`；
   - 校验 `.service.template` 与 `.desktop.template` 关键占位符与 `/irs` URL；
   - 验证 `doctor_rk3588.py --json` 返回结构化 JSON 且在 Windows/Linux 均能正常退出。
2. 在 `.venv` 中运行 `pytest backend/tests/test_rk3588_scripts.py` 全绿；
3. 将精简交付报告写入 `docs/features/rk3588-live-irs/reports/IRS_WO_004_REPORT.md`。
