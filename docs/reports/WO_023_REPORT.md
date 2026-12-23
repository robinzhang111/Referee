# WO-023 交付报告

## 1. 改动文件

- `backend/app/detectors/vlm_boundary.py` 增加可选粗扫和窄窗精扫，供起点、终点和联合入口共用。精扫沿用 FFmpeg 源 PTS 标注，逐侧校验并保留可用的粗定位。
- `tests/test_vlm_two_stage.py` 新增 10 项离线测试，以真实合成 MP4 抽帧，注入模拟 HTTP。
- `docs/reports/WO_023_REPORT.md` 记录交付结果。

## 2. 执行命令与测试结果

在 `backend` 下使用项目 `.venv` 的 Python 3.14.3，设置 `PYTHONDONTWRITEBYTECODE=1`。测试媒体和数据库位于临时目录。FastAPI 回归使用本机回环，VLM 测试使用注入的传输函数。

### 专项与兼容回归

- `.\.venv\Scripts\python.exe -B -m pytest -c pyproject.toml -v -p no:cacheprovider ../tests/test_vlm_two_stage.py ../tests/test_reporting_and_vlm_detectors.py` 通过 22 项，0 失败、0 跳过。
- 20 秒合成 MP4 验证 1 fps 粗扫、3 fps 精扫、窄窗与源 PTS、联合精扫的合并及拆分、双向单插件，以及每次精扫请求帧数限制。
- 覆盖粗扫为空、精扫为空或越界、无效 JSON 和 HTTP 失败回退。显式关闭两阶段时，请求体、请求次数和证据与旧调用一致。

### 全量回归

- `.\.venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider` 在当前工作区收集 487 项，484 项通过、3 项失败。新增 10 项均通过。
- 用 `pytest -c pyproject.toml -v -p no:cacheprovider --tb=short` 指定下列三个用例隔离复跑，全部复现。
  - `tests/test_schema_and_seed.py::test_alembic_empty_database_upgrade` 和 `tests/test_targeted_search_and_end_api.py::test_upgrade_existing_database_preserves_clip_links_and_validates_end_source` 仍断言迁移头为 `0002`，实际为 `0003`。
  - `tests/test_schema_and_seed.py::test_restart_preserves_seed_and_user_data` 在同一临时数据目录启动第二个 TestClient，触发 `InstanceAlreadyRunning`。

## 3. 契约与已知边界

- 默认 `two_stage=False`，沿用 `sample_fps`。启用后默认 `coarse_fps=1.0`、`fine_fps=3.0`、`fine_window_radius_sec=2.5`、`max_fine_frames=16`。
- 只有合法粗定位会触发该侧精扫。两侧合计在帧数上限内时共用一次精扫请求，否则按侧分发。预算不足时围绕粗定位缩短窄窗，维持精扫抽样率。精扫时间必须同时满足该侧业务边界和实际精扫窄窗。
- 两阶段证据按侧记录 `stage_used`、`coarse_sec`、`fine_sec` 和 `fine_frame_times_sec`。`api_calls` 与 `total_frames_sent` 统计整个调用的请求尝试和随请求提交的帧数，包括失败的传输尝试。精扫失败时保留粗定位的时间、置信度和脱敏理由。
- 帧率和时间标签已离线验证。模型定位误差还取决于真实画面和端点模型，不能从抽帧间隔直接推导。

## 4. 遗留阻塞项

- 全量绿灯需 WO-022 集成侧对齐迁移断言和重启测试的实例生命周期。相关文件超出 WO-023 的独占写入边界。
- 实际 VLM 模型的起止误差、延迟和请求成本仍需在获准使用的真实比赛录像上测量。
