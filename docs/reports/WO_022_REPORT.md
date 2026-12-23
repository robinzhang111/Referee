# WO-022 交付报告

## 1. 改动文件

- `backend/alembic/versions/0003_add_query_indexes.py` 增加 6 组查询索引，支持升级和降级。
- `backend/app/media/clipper.py` 实现重编码两段式定位和缩略图输入定位。`backend/app/services/clip_service.py` 将批量 FFmpeg 编码限制为最多 2 个线程，随后由任务线程串行写库。
- `backend/app/services/media_service.py` 提供共用的 512 KiB Range 缓冲。`backend/app/api/media.py` 和 `backend/app/api/clips.py` 接入素材和片段流。
- `backend/app/db/instance_lock.py` 增加数据目录锁和 PID、端口元信息。`backend/app/config.py`、`backend/app/main.py` 和 `start.cmd` 接入启动检查和生命周期释放。
- `backend/app/logging_utils.py` 与 `backend/app/main.py` 接入 UTF-8 结构化轮转日志。`backend/app/api/system.py` 增加 `GET /api/system/logs`。
- `tests/test_perf_and_stability.py` 增加 9 项专项验收。

## 2. 命令与测试结果

在 `backend` 下使用项目虚拟环境 Python 3.14.3、pytest 9.2.0 和本机 FFmpeg 9.0.2。`$testBase` 为每次运行各自的短路径临时目录。

```powershell
.\.venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider --tb=short --basetemp $testBase ../tests/test_perf_and_stability.py ../tests/test_media_engine.py
.\.venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider --tb=short --basetemp $testBase
```

- 专项与媒体回归共 35 项通过，含 72 个子测试。覆盖索引升降级、时长误差小于 0.25 秒及首帧对照、四段并发编码与串行提交、Range 字节边界、Windows 跨进程锁与重启释放、日志轮转和凭据脱敏，以及两段内嵌 PowerShell 语法检查零错误。
- 全量共收集 477 项，474 通过、3 失败、167 个子测试通过，零跳过。两次运行均有 1 条 Starlette `TestClient` 的 HTTPX 弃用提示。
- 1 小时、320×180、30 fps 的 H.264 合成源，截取 3577.4–3579.9 秒。同编码参数各运行三次，仅计 FFmpeg 耗时，中位数由 2.881 秒降至 0.096 秒，约 29.9 倍，产物时长误差均小于 0.25 秒。

## 3. 差异与已知边界

- 索引由迁移管理，ORM 元数据保持工单允许的写入范围。批量截片的数据库插入和提交继续由单一任务线程串行处理。
- Range 按契约使用 512 KiB 文件读缓冲和响应块。旧响应块上限为 1 MiB，文件打开使用默认缓冲。本次验证了字节边界，未测量吞吐变化。
- FFmpeg 性能数字来自本机合成素材，暂未用真实高码率比赛录像验收。隔离测试未使用项目 `data/` 中的业务文件。
- Windows 由 `start.cmd` 把实际选中的端口传给服务。正常退出释放操作系统锁并移除 `.server.json`，保留 `.server.lock` 文件供下次加锁。日志按 5 MiB 轮转，保留 3 份备份。

## 4. 遗留阻塞

- `tests/test_schema_and_seed.py::test_alembic_empty_database_upgrade` 预期最新版本为 `0002`。`tests/test_targeted_search_and_end_api.py::test_upgrade_existing_database_preserves_clip_links_and_validates_end_source` 同时升级到 `head` 并断言 `0002`。实际最新版本已经是 `0003`。
- `tests/test_schema_and_seed.py::test_restart_preserves_seed_and_user_data` 在首实例仍运行时启动第二实例，触发同一数据目录的互斥锁。重启场景需先结束首实例。
- 两份现有测试位于 WO-022 的独占写入边界之外，待获得授权后最小同步断言和重启顺序，并复跑全量回归。
