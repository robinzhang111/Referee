# WO-036 交付报告

## 1. 改动文件

- `backend/app/services/clip_service.py` 实现重切版本化和手动合并截片，复用片段、缩略图及关键帧的清理逻辑。
- `backend/app/services/analysis_service.py` 实现同批补哨合并、单条与批量误报清理，并保留误报事件供难负样本训练。
- `backend/app/schemas/clip.py`、`backend/app/api/clips.py` 增加 `POST /api/clips/merge`。
- `backend/app/schemas/analysis.py`、`backend/app/api/analysis.py` 增加阈值校验和 `POST /api/whistle-events/batch-dismiss`。
- `tests/test_recut_and_whistle_workflow.py` 增加真实合成媒体专项。

## 2. Python、命令和结果

使用 `backend/.venv` 的 Python 3.14.3。测试数据库、已上传原片和派生文件均在隔离临时目录。

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider --tb=short --basetemp $testBase ..\tests\test_recut_and_whistle_workflow.py
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider --tb=short --basetemp $testBase ..\tests tests
```

- `pip check` 通过，专项 5 项通过。覆盖旧文件句柄与 `PermissionError` 模拟、复盘与修订保留、Range、连续补哨及阈值覆盖、误报样本计数、手动合并及失败回滚。
- 专项与重切、分析、定向搜哨相关回归共 45 项，44 通过、1 失败。全量共 551 项，550 通过、1 失败、零跳过，167 个子测试通过，耗时 191.54 秒。失败均为下述历史断言。全量有 1 条 Starlette TestClient 的 HTTPX 弃用提示。

## 3. 与工单的差异或已知边界

- 重切后的物理路径带新版本号，下载文件名保持稳定。旧文件无法删除时记录警告，解除占用后可在孤儿体检中清理。
- 同批自动合并保留最早一声的时间和置信度，起止边界分别采用最早和最晚值及各自来源。全量分析和定向搜哨均支持 `params.merge_play_gap_sec`，默认 `3.5` 秒，`0` 关闭。
- 难负样本沿用现有数据集资格规则。素材至少有一条可用正样本时，预览才汇总该素材的误报。

## 4. 遗留阻塞

- `tests/test_recut_and_zip_export.py::test_recut_keeps_review_history_and_updates_media` 断言重切前后物理路径相等。该断言位于 WO-036 独占写边界外，待授权只同步这一条断言。
