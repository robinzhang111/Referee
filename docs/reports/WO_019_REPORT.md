# WO-019 交付报告

## 1. 改动文件

- `backend/app/detectors/audio_windows.py`、`onnx_audio.py`、`whistle_baseline.py`、`whistle_onnx.py` 合并和裁剪搜索窗，按窗 seek 解码并还原候选和分段证据的绝对秒数。ONNX 会话在同一批搜索窗内复用。
- `backend/app/detectors/base.py`、`schemas.py`、`registry.py`、`pipeline.py` 和 `__init__.py` 增加终点协议、注册类别、管线接入和公开导出。
- `backend/app/detectors/reporting_end.py` 实现固定后滚、记录台运动／比赛恢复／镜头切离，以及可选 YOLO-Pose 手势与离台检测。
- `backend/app/detectors/vlm_boundary.py` 实现双方向插件及联合调用。用 FFmpeg 提取内存 JPEG 和实际源帧 PTS，经可注入的 OpenAI 兼容 HTTP 发送，按源视频秒数校验返回。
- `tests/test_reporting_and_vlm_detectors.py` 新增 12 项离线测试。`tests/test_detectors.py` 仅同步完整注册表断言。
- `docs/reports/WO_019_REPORT.md` 记录本次交付。

## 2. 执行命令与测试结果

在 `backend` 下使用项目 `.venv` 的 Python 3.14.3，设置 `PYTHONDONTWRITEBYTECODE=1`。Windows API 测试使用本机回环，测试素材、模型和数据库均位于临时目录。VLM 测试注入 HTTP 响应。

### 专项与兼容回归

- `.\.venv\Scripts\python.exe -B -m pytest -c pyproject.toml -v -p no:cacheprovider ../tests/test_reporting_and_vlm_detectors.py ../tests/test_detectors.py ../tests/test_whistle_onnx.py` 通过 82 项及 33 个子测试。
- 兼容修复后，`.\.venv\Scripts\python.exe -B -m pytest -c pyproject.toml -v -p no:cacheprovider --tb=short -x ../tests/test_analysis_and_clips_api.py ../tests/test_reporting_and_vlm_detectors.py` 通过全部 42 项。
- 20 秒合成 WAV 的两个检测路径在局部窗均只返回 15 秒附近的哨声。测试检查 FFmpeg seek 参数和 ONNX 证据时间偏移，ONNX 窗口得分使用注入会话。
- 真实 FFmpeg 合成 MP4 覆盖记录台恢复安静、比赛恢复、硬切及未知降级。姿态测试注入连续 17 点输出。真实 JPEG 请求体、中文理由、非法秒数、错误脱敏和缺少密钥均离线验证。
- 补验 `.\.venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider ../tests/test_reporting_and_vlm_detectors.py` 通过 12 项，新增覆盖未知终点的 25 秒回退上限及非帧对齐 seek 后的实际源帧时间戳。4 fps 录像从 1.1 秒开始抽帧，标记为实际的 1.25、2.25、3.25 秒。另用容器起始 PTS 为 5 秒的合成文件复核了源视频相对时间。

### 全量回归

- 首轮因旧入库路径把 `end_source` 传入尚未迁移的 `WhistleEvent`，出现 18 项失败。检测器层随后保留旧 `asdict(event)` 投影，供旧 ORM 继续使用。
- `.\.venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider --tb=short` 复跑通过 461 项（原有 451 项及新增 10 项）和 167 个子测试，0 失败、0 错误、0 跳过，耗时 114.78 秒。另有 1 条 Starlette 测试客户端的 `httpx` 弃用警告。
- 时间戳和兜底上限补验后，在 Windows 常规短临时目录再次执行全量，最终 `463 passed, 1 warning, 167 subtests passed in 115.23s`，0 失败、0 错误、0 跳过，包含真实 Uvicorn 冒烟测试。

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
$testBase = Join-Path ([System.IO.Path]::GetTempPath()) ('rr19-' + [guid]::NewGuid().ToString('N').Substring(0,6))
.\.venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider --basetemp $testBase
```

## 3. 契约与已知边界

- `run_detection_pipeline` 可选传入 `search_windows`、`reporting_end_detector` 和 `reporting_end_params`。未选终点插件时维持旧后滚行为，显式选择 `fallback_end_window` 时默认后滚 8 秒，截断到素材末尾。插件配置了观察上限时，有效终点和未知结果的兜底均受该上限约束。
- `PipelineEvent(..., end_source=...)` 与 `event.end_source` 支持新字段，默认 `fallback`。旧 `asdict(event)` 投影保留旧字段集合，WO-020 持久化层应显式读取 `event.end_source`。
- 旧 `list("whistle")` 和 `list("possession")` 保持原顺序。VLM 起点可通过 `get("vlm_possession_start", "possession")` 取用，或用 `list("possession", include_on_demand=True)` 列出。终点通过 `list("reporting_end")` 列出。注册和列出插件无需权重或凭据。
- 联合 VLM 入口 `detect_boundaries_with_vlm` 每次调用发送一次请求，单向插件只提取对应时间侧。默认抽帧间隔为 1 秒，时间标签由 FFmpeg 输出帧的 PTS 和时间基计算。密钥只从 `VLM_API_KEY` 读取，不写入证据或日志。HTTP 错误不透传响应内容。
- 姿态底座接受 RGB/NCHW 输入、YOLO-Pose 56 通道原始输出或每人 57 列的后处理输出。记录台区域与收手、离台是启发式证据，真实录像效果尚待验收。

## 4. 遗留阻塞项

- 实战验收需真实篮球录像、可选裁判姿态权重和获准处理录像的 VLM 端点。数据库与 API 接入由 WO-020 承接。
