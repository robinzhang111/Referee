# WO-016 交付报告

## 1. 改动文件

- `backend/app/detectors/whistle_baseline.py` 在原窄带能量比与 SNR 筛选上增加频谱集中度、相邻命中帧峰频检查和滑动 RMS 噪底。输出 `tonality`、`noise_floor_rms`、`freq_std_hz`。
- `backend/app/detectors/possession_video.py` 增加短黑白及低方差过渡和跨三区运动重心转换。保留硬切、静止后起动及未知降级。
- `tests/test_local_detectors_v2.py` 新增 9 项真实合成 WAV 和 FFmpeg MP4 测试。
- `docs/reports/WO_016_REPORT.md` 记录本次交付。

## 2. 执行命令与测试结果

在 `backend` 下使用项目 `.venv` 的 Python 3.14.3，设置 `PYTHONDONTWRITEBYTECODE=1`。测试数据写入临时目录，Windows API 测试使用本机回环。

### 专项与兼容回归

- `.\.venv\Scripts\python.exe -B -m pytest -c pyproject.toml -v -p no:cacheprovider ../tests/test_local_detectors_v2.py ../tests/test_detectors.py ../tests/test_possession_detectors.py ../tests/test_benchmark_whistle.py` 通过 85 项及 95 个子测试，0 失败、0 跳过。
- 合成 WAV 中仅检出 3200 Hz 稳定哨音，欢呼模拟白噪声和随机跳频均为 0 误报。0.03 与 0.009 幅值均通过自适应检测。
- 双向快攻的设定起点为 3.5 秒，检测均返回 3.75 秒。设定 3.6 秒结束的黑白过渡均返回 3.5 秒。均匀运动返回未知，管线降级为 `fallback`。

### 全量回归

- `.\.venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider` 通过 444 项（原有 435 项及新增 9 项）和 167 个子测试，0 失败、0 错误、0 跳过，耗时 112.48 秒。另有 1 条 Starlette 测试客户端的 `httpx` 弃用警告。

## 3. 契约与已知边界

- 两个插件的旧测试均锁定公开版本 `1.0.0`，所以保留版本和注册名称。所有旧参数键保留。
- `min_tonality` 默认 .42，设为 0 可关闭；`max_freq_jump_hz` 默认 650 Hz。`adaptive_noise_floor` 默认打开，用最近约 1.5 秒 RMS 的低四分位估计背景。在安静录音中降低默认门槛，显式设置的 `min_rms` 仍为硬门槛。置信度沿用窄带能量比。
- 快攻以画面坐标中的运动重心为依据。起点仍受 `min_lead_sec` 约束，跨场证据可在起点之后、哨声之前确认。镜头横移也可能产生类似轨迹，真实场馆的误报率及定位精度待测。

## 4. 遗留阻塞项

- 离线专项无阻塞。真实录像需验证不同录音增益、转播切换、跟拍和固定机位下的效果。
