# WO-026 交付报告

## 1. 新增和改动文件

- `backend/alembic/versions/0004_add_clip_keyframes.py`、`backend/app/db/models.py` 增加关键帧表、删除级联和索引声明。
- `backend/app/api/clips.py`、`backend/app/schemas/clip.py`、`backend/app/services/clip_service.py` 提供列表、上传、取图和删除，并在删片段时清理标注图。删比赛复用现有比赛文件目录清理。
- `backend/app/services/maintenance_service.py` 登记标注图文件引用。现有存储统计按比赛片段目录计入标注图字节。
- `backend/app/services/review_service.py` 将已保存的标注图纳入筛选教学包，写入 CSV 和 JSON 中的包内路径。
- `backend/app/schemas/analysis.py`、`backend/app/services/analysis_service.py` 实现两条检测 API 的三档预设和显式参数覆盖。
- `tests/test_keyframes_and_sensitivity_api.py` 新增专项。`tests/test_schema_and_seed.py`、`tests/test_targeted_search_and_end_api.py` 同步迁移版本及新表断言。

## 2. 命令和测试结果

在 `backend` 下使用项目虚拟环境 Python 3.14.3 和 pytest 9.2.0。各命令的 `$testBase` 为独立临时目录。

```powershell
.\.venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider --tb=short --basetemp $testBase ../tests/test_keyframes_and_sensitivity_api.py ../tests/test_schema_and_seed.py ../tests/test_targeted_search_and_end_api.py ../tests/test_recut_and_zip_export.py
.\.venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider --tb=short --basetemp $testBase
```

- 专项与相关回归 49 项通过，其中新增专项 15 项。实测 `0003 → 0004 → 0003`，且 `compare_metadata` 为空。API 用例覆盖 FFmpeg 生成的 PNG/JPEG、图片魔数和大小限制、写入失败回滚、删除、孤儿保护和实际 ZIP 内容。
- 全量收集 510 项，509 通过、1 失败、167 个子测试通过，零跳过，耗时 178.17 秒。专项和全量各有 1 条 Starlette `TestClient` 的 HTTPX 弃用提示。

## 3. 与工单的差异及已知边界

- 教学包的 `reviews.json` 中 `keyframes` 为包内相对路径数组，`reviews.csv` 对应列使用分号分隔。标注图独立打包，视频缺失时仍保留可读取的标注图。
- 三种检测器的参数透传由替身检测器捕获验证。灵敏度预设的真实比赛检出率未在本工单评估。

## 4. 遗留阻塞

- 唯一失败为 `tests/test_perf_and_stability.py::test_query_indexes_upgrade_and_downgrade`。WO-022 索引用例升级至 `head` 后断言 `0003`，当前实际为 `0004`。该文件位于 WO-026 写入清单之外，待授权将升级目标固定为其原本验证的 `0003`，随后复跑全量。
