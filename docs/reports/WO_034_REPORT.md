# WO-034 交付报告

## 1. 改动文件

- `backend/alembic/versions/0005_add_media_source_mode.py`、`backend/app/db/models.py` 增加媒体存储模式、外部路径及枚举校验。
- `backend/app/schemas/media.py`、`backend/app/api/media.py` 和 `backend/app/services/media_service.py` 增加免复制直连、头尾采样去重、媒体物理路径解析和波形缓存。直连复用上传的自动分析与截片触发逻辑。
- `backend/app/services/analysis_service.py` 使用统一路径解析。截片、重切与批量截片通过已有的 `media_context` 读取源文件。
- `backend/app/services/maintenance_service.py` 排除直连逻辑键，保留实际波形、截片和关键帧文件引用。存储统计按系统实际落盘文件计量。
- `backend/tests/test_media_link_import.py` 覆盖直连验证、读取、自动截片、删除保护与迁移。

## 2. 命令与测试结果

在 `backend` 下使用项目虚拟环境 Python 3.14.3，测试均使用隔离临时目录。

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider --basetemp $testBase tests/test_media_link_import.py
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider --basetemp $testBase ..\tests tests
```

- `pip check` 通过，专项 5 项通过。验证了带引号的中文路径、无复制、同场去重、Range 206、波形、下载、截片与重切、自动截片、两类删除均保留原片，以及原片移走后返回中文 404。
- 全量 538 项中 535 通过、3 失败、零跳过，167 个子测试通过，耗时 241.97 秒。专项和全量各有一条 Starlette TestClient 的 HTTPX 弃用警告。

## 3. 与工单的差异及已知边界

- 仓库现有 `0005` 已用于比赛存储目录。新迁移保留工单指定文件名，实际修订号为 `0006`，父版本为 `0005`。已验证 `0004 → 0005 → 0006 → 0005 → 0004`、ORM 对齐和既有媒体及片段保留。降级会移除直连专用字段，关联路径随之丢失。
- 首次请求波形时解码并写入系统缓存。直连请求只读取头尾样本和 FFprobe 元数据，原片需位于系统文件目录及数据目录之外。采样指纹用于同场快速去重，未读取的中段不能参与判重。
- Windows 本机对三份独立 4 GiB 稀疏合成 MP4 的首次直连分别耗时 0.929、1.235、1.081 秒，未稳定达到 1 秒。预读同一份文件的采样后，直连耗时 0.107–0.142 秒，后两次采样耗时 0.0036–0.0039 秒，第一次采样耗时 0.985 秒。这组数据覆盖稀疏合成文件，真实高码率原片和其他磁盘的耗时待测。

## 4. 遗留阻塞

- `tests/test_schema_and_seed.py::test_alembic_empty_database_upgrade` 和 `tests/test_targeted_search_and_end_api.py::test_upgrade_existing_database_preserves_clip_links_and_validates_end_source` 将 `head` 写死为 `0005`，实际为 `0006`。
- `tests/test_media_api.py::test_video_upload_metadata_waveform_and_duplicate` 的精确字段集合缺少工单要求的 `source_mode`、`external_path`。
- 三份旧测试均在 WO-034 的独占写入边界外，待授权同步这三处断言并复跑全量。
