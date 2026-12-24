# IRS-WO-004 交付报告

## 1. 新增文件

- `scripts/rk3588/.gitattributes` — 将 Bash 脚本的 Git 检出换行固定为 LF。
- `scripts/rk3588/install_rk3588.sh` — 检查 ARM64/Linux 和部署依赖，安装虚拟环境，准备前端产物，配置用户组，按需安装自启项。
- `scripts/rk3588/referee-irs.service.template` — 以桌面账号启动 Uvicorn，配置失败重启和 15 秒停机窗口。
- `scripts/rk3588/kiosk_launch.sh`、`scripts/rk3588/referee-irs-kiosk.desktop.template` — 桌面登录后等待后端就绪并打开 Chromium 全屏 `/irs`。
- `scripts/rk3588/doctor_rk3588.py` — 设备和依赖自检、JSON 报告、可选合成源瞬切基准。
- `scripts/rk3588/README.md` — 接线、安装、自启动和现场排障。
- `backend/tests/test_rk3588_scripts.py` — Bash 语法和换行、模板渲染、跨平台自检逻辑的隔离测试。
- `docs/features/rk3588-live-irs/reports/IRS_WO_004_REPORT.md` — 本报告。

## 2. 实际执行命令与结果

| 命令 | 结果 |
| --- | --- |
| `git branch --show-current` | `feat/rk3588-live-irs` |
| `& backend/.venv/Scripts/python.exe --version` | Python 3.14.3 |
| `git check-attr text eol -- scripts/rk3588/install_rk3588.sh scripts/rk3588/kiosk_launch.sh` | 两个脚本均为 `text: set`、`eol: lf` |
| `& backend/.venv/Scripts/python.exe -B scripts/rk3588/doctor_rk3588.py --json --smoke-cut` | Windows 原生退出 0。命中微调 ONNX，生成 4 个闭合片段，流复制输出 4.032 秒，耗时 102.79 ms。 |
| `& backend/.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider backend/tests/test_rk3588_scripts.py` | 最终 7 通过、0 失败、0 跳过。沙箱内首次运行有 2 项因 Git Bash 无法创建 MSYS 内核对象而失败，允许 Git Bash 在沙箱外启动后通过。 |

## 3. 已知边界与部署约定

- 默认端口为 8000，可用 `PORT` 同步配置 systemd 与 Kiosk。应用依赖当前特性版本的 `frontend/dist`。安装脚本在产物缺失时运行 `npm ci` 和 `npm run build`。
- Rockchip FFmpeg 和 Chromium 由板卡镜像或现场账号准备。编码器探测检查 FFmpeg 是否列出 `h264_rkmpp`。安装脚本检测到缺失时告警，现有采集逻辑可在 `auto` 模式走软件回退。
- 桌面自启由 XDG 自启项触发。通电直达大屏需要系统的桌面自动登录。Linux 自检逻辑已做离线模拟，Windows 运行了原生 CLI 及软件合成源基准。

## 4. 遗留验收

- 在 RK3588 板上运行安装与自检，验证实际 UVC/ALSA 画音、MPP 编码、重启自动进入 `/irs` 和触控交互。
- 用真实采集做吹哨回放延迟和整场录像验收。停止 systemd 服务后确认 MP4 能完整播放。
