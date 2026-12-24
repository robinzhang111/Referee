# RK3588 场边 IRS 部署

## 1. 接线与系统准备

1. 开机前接好触摸屏的 HDMI/DP 显示线、USB 触控线和供电。启动 RK3588 ARM64 Ubuntu/Debian，登录用于值守的普通桌面账号。
2. 将影石相机切到 UVC/摄像头模式，直连板端 USB 3.0。装好相机供电后，再接独立 USB 麦克风或无线领夹麦的 USB 接收器。
3. 准备 Python 3.11+ 及对应的 venv 包、FFmpeg/ffprobe、`alsa-utils`、`v4l-utils`、curl 和 Chromium。Debian 可用 `sudo apt install python3-venv alsa-utils v4l-utils curl chromium`，Ubuntu 按镜像支持选择 Chromium 包或 Snap。若没有当前特性分支构建的 `frontend/dist`，准备 Node.js 22.12+ 和 npm。
4. 优先使用板卡镜像配套的 FFmpeg。若下列命令无输出，按 [ffmpeg-rockchip 安装说明](https://github.com/nyanmisaka/ffmpeg-rockchip) 安装与板卡 BSP、MPP 和 RGA 匹配的构建，把 FFmpeg 和 ffprobe 放到服务可见的标准路径（例如 `/usr/local/bin`）。编码器列表用于确认构建支持，实际编码还需板端设备权限和驱动验证。

```bash
ffmpeg -hide_banner -encoders | grep h264_rkmpp
v4l2-ctl --list-devices
LC_ALL=C arecord -l
```

## 2. 一键安装与开机自启

在仓库根目录用桌面值守账号运行。脚本按需调用 sudo，安装 ONNX 依赖，复用现有前端产物或构建缺失的产物，并将账号加入 `video` 和 `audio` 组。

```bash
bash scripts/rk3588/install_rk3588.sh --install-systemd
backend/.venv/bin/python scripts/rk3588/doctor_rk3588.py --json --smoke-cut
```

默认端口为 8000。可用 `PORT=8011 bash scripts/rk3588/install_rk3588.sh --install-systemd` 同时修改服务和 Kiosk 的端口。省略 `--install-systemd` 可只安装依赖、准备前端产物和配置用户组。切换代码版本后，如复用已有前端产物，请先用对应版本重新构建。重新安装服务会重启后端，建议安排在录制结束后。

当前账号若新加入设备组，请注销后重新登录，或重启。在桌面登录管理器为值守账号配置自动登录。systemd 在开机时启动后端，桌面会话登录后按 XDG 自启项启动 Kiosk，等待 `/api/health` 后全屏打开 `/irs`。服务监听所有网卡，场边部署应使用受控网络。

## 3. 现场验收与排障

- 在 `/irs` 选择 **V4L2**、对应的 `/dev/videoN` 和领夹麦的 ALSA 输入 `hw:CARD,DEVICE`。使用实际相机支持的采集模式。可先用 `auto`，再显式选择 `h264_rkmpp` 验证硬编。若设备列表中存在同一相机的多个节点，用 `v4l2-ctl -d /dev/videoN --list-formats-ext` 查找可采集视频的节点。硬编打开失败时，核对板卡驱动与 MPP 设备权限，再用 `libx264` 做软件对照。
- 自检脚本优先查找 `models/finetuned/frame_mn10.onnx`，其次是 `models/frame_mn10.onnx`。普通检查报告会保留缺件警告并退出 0。显式请求的合成测试失败时退出 1。该基准使用软件编码与 4 个 1 秒闭合切片，`cut_elapsed_ms` 仅衡量流复制切片，不含采集预热。现场另外测试真实画音、吹哨回放、触控、整场录制和服务停止后的 MP4 播放。
- Linux 优先使用可写的 `/dev/shm`。预留至少 512 MiB 可用空间，可按板卡内存临时扩至 1 GiB。需要开机即生效时，按镜像的挂载配置持久化容量。

```bash
df -h /dev/shm
sudo mount -o remount,size=1G /dev/shm
```

- Kiosk 超时先查服务日志，然后在当前桌面会话手动启动。以下命令以端口 8000 为例。

```bash
systemctl status referee-irs.service
journalctl -u referee-irs.service -b
curl -fsS http://127.0.0.1:8000/api/health
bash scripts/rk3588/kiosk_launch.sh 8000
```

Windows 可从仓库根目录运行同一自检，设备列表通过 DirectShow 探测。

```powershell
& .\backend\.venv\Scripts\python.exe .\scripts\rk3588\doctor_rk3588.py --json --smoke-cut
```
