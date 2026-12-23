# 媒体存储与文件命名改造

## 改动文件

- 配置与数据库：`backend/app/config.py`、`backend/app/main.py`、`backend/app/db/models.py`、`backend/app/db/backup.py`、`backend/alembic/versions/0005_add_match_storage_folder.py`。
- 存储与业务：`backend/app/media/storage.py`、`backend/app/services/{match,media,clip,maintenance,report,review}_service.py`。
- 接口与响应：`backend/app/api/{matches,clips,reports,system}.py`、`backend/app/schemas/{match,clip,system}.py`。
- 验证：`tests/conftest.py`、`tests/test_{analysis_and_clips_api,keyframes_and_sensitivity_api,maintenance_and_batch_api,matches_api,media_api,perf_and_stability,recut_and_zip_export,reviews_search_export_api,schema_and_seed,targeted_search_and_end_api}.py`、`scripts/e2e_smoke.py`。

## 验证

- 使用 `backend/.venv/Scripts/python.exe`（Python 3.14.3）。
- 以隔离数据库执行 `python -m alembic -c backend/alembic.ini upgrade 0004`、`upgrade head`、`downgrade 0004`、`upgrade head` 和 `current`。最终版本为 `0005 (head)`。
- 全量命令为 `python -m pytest tests --basetemp .pytest_cache/storage-checked -q`，设置 `PYTHONPATH=backend` 与 `PYTHONUTF8=1`。513 项通过，167 个子测试通过，1 条 Starlette TestClient 弃用警告。

## 交付边界

- 默认媒体根目录为 `比赛数据`，支持 `FILES_DIR`。直接构造 `Settings(data_dir=...)` 且未设置 `FILES_DIR` 时，沿用测试隔离目录 `<data_dir>/files`。
- 比赛子目录随素材写入创建。旧库记录保留原索引，仍可读取和备份 `data/files` 中的旧素材。旧比赛在首次写入新布局时分配 `storage_folder`。
- 重切逐个原子替换视频和缩略图。替换或提交失败时尝试恢复已替换的文件。HTML 报告下载和 ZIP 教学包写入 `导出文件`。
- 当前 Windows 沙箱的默认临时目录较深，媒体路径可能触及系统路径长度限制。全量测试使用仓库内较短的隔离临时目录。

## 遗留阻塞

- 迁移和媒体链路验证使用隔离库与合成素材。实际比赛库待部署联调。
