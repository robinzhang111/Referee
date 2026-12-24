# IRS-WO-002 交付报告

## 改动文件

- `backend/app/live/stream_whistle.py` 实现 32 kHz PCM 缓存、2 秒窗口、0.5 秒步进、混合推理和默认 3.5 秒冷却。
- `backend/app/live/service.py` 编排采集、延迟截片、入库、误报 WAV、SSE 与停机。
- `backend/app/schemas/live.py`、`backend/app/api/live.py` 实现冻结的 REST 和 SSE 契约。
- `backend/app/api/router.py` 挂载 `live.router`。`backend/app/main.py` 在 lifespan 管理服务。
- `backend/tests/test_live_irs_api.py` 覆盖 Fake 采集、持久化、重试、推送、误报留样和物理检测。
- `docs/features/rk3588-live-irs/reports/IRS_WO_002_REPORT.md` 记录交付验证。

## 验证

在 `feat/rk3588-live-irs` 仓库根目录，使用 `backend/.venv/Scripts/python.exe`（Python 3.14.3）。

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
backend/.venv/Scripts/python.exe -m pytest -c backend/pyproject.toml backend/tests/test_live_irs_api.py -p no:cacheprovider --basetemp ../.irs02-api-final-b698 -q --tb=short
backend/.venv/Scripts/python.exe -X utf8 -m pytest -c backend/pyproject.toml tests backend/tests -p no:cacheprovider --basetemp ../.irs02-full-utf8-b698 -q -ra --tb=short
git diff --check -- backend/app/api/router.py backend/app/main.py
```

- 定向用例 5 项通过。另用 `backend/.venv/Scripts/python.exe -` 调用 pytest，并阻断 IRS-01 三个模块的导入，5 项也全部通过。
- UTF-8 模式全量 565 项通过，167 个子测试通过，0 失败、0 跳过，耗时 224.17 秒。pytest 报告 1 条 TestClient 与 HTTPX 的弃用警告。首轮全量唯一失败项 `test_disjoint_matches_and_yolo_layout` 在 Windows 下用默认 GBK 读取 UTF-8 YAML，启用 `-X utf8` 后复测通过。定向首跑使用沙箱默认临时目录时遇到 Windows 长路径，使用短 `--basetemp` 后通过。
- 已跟踪改动通过 `git diff --check`。
- 使用 `$env:PYTHONPATH='backend'` 与 `backend/.venv/Scripts/python.exe -` 运行隔离联调脚本。真实 IRS-01 合成源为 320×180、15 fps，启用仓库 FrameMN10 权重和 FFmpeg。检测到 0.000 秒、3.988 秒两次哨声，片段分别覆盖至 3.032 秒、7.032 秒。两次流复制耗时分别为 108.7 ms、133.4 ms。片段流、缩略图、整场录像封口和 32 kHz WAV 均通过检查。

## 已知边界

- 自动截片在 `t0 + post_roll_sec` 到期后，等待覆盖后滚终点的 GOP 封口。入库记录实际 GOP 边界，起始请求窗口合计上限为 60 秒。手动截片立即使用已封口的缓存，兼容接收 `post_roll_sec`。上述流复制耗时仅测量切片拼接。
- 听哨窗口保留 2 秒有效 PCM。当前权重要求固定长度 16 kHz 输入，推理时抗混叠降采样，再补零至模型要求的长度。推理积压时优先处理较新的窗口。
- 媒体行作为实时事件和片段的宿主。整场录像单独保存在比赛目录的 `整场录像/`，避免被素材孤儿清理识别为可删除文件。状态中的 `encoder` 表示请求配置，`auto` 的实际选择由 IRS-01 完成。
- 停止时取消尚未开始的自动截片。难负样本优先读取当前会话 PCM，缓存未命中时从片段解码。无可提取音频时返回 `hard_negative_saved=false`。片段文件清理沿用项目的提交后清理策略。

## 遗留阻塞项

- Windows 合成源已联调。实体摄像头、麦克风和 RK3588 实机延迟由后续整机验收验证。

