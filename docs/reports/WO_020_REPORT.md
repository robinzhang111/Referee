# WO-020 交付报告

## ① 改动与新增文件

- `backend/alembic/versions/0002_add_end_source.py`、`backend/app/db/models.py`、`backend/app/schemas/analysis.py` 增加 `end_source` 字段、默认值及枚举约束。
- `backend/app/config.py`、`backend/app/schemas/system.py`、`backend/app/services/pipeline_defaults_service.py` 切换按需默认值，增加终点检测器、90 秒搜索半径、五个权重文件状态与 VLM 配置探测。
- `backend/app/api/analysis.py`、`backend/app/services/analysis_service.py` 接入局部搜哨和选中事件双向定界，复用 SSE 和截片服务。入库显式读取 `event.end_source`，人工修改终点时保留原值记录并标记 `manual`。
- 新增 `tests/test_targeted_search_and_end_api.py`。按工单同步 `tests/test_auto_pipeline_api.py` 的默认配置断言。经续作确认，另外仅同步 `tests/test_analysis_and_clips_api.py` 的响应字段集合与 `tests/test_schema_and_seed.py` 的迁移版本断言。
- `docs/reports/WO_020_REPORT.md` 为本报告。

## ② 实际命令与结果

在 `backend` 使用项目 `.venv` 的 Python 3.14.3、pytest 9.2.0 和本机 FFmpeg。测试素材与数据库写入隔离临时目录。沙箱重定向的长路径会导致媒体上传夹具写入失败，最终验证使用常规 Windows 短临时目录及本机回环。

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$testBase = Join-Path ([System.IO.Path]::GetTempPath()) ('rr20-' + [guid]::NewGuid().ToString('N').Substring(0,6))
.\.venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider --basetemp $testBase ../tests/test_targeted_search_and_end_api.py ../tests/test_auto_pipeline_api.py ../tests/test_analysis_and_clips_api.py ../tests/test_schema_and_seed.py
$testBase += '-all'
.\.venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider --basetemp $testBase
```

- WO-020 专项 5 项通过，专项与相关回归合计 66 项通过。
- 最终全量 `468 passed, 1 warning, 167 subtests passed in 135.97s`，零失败、零跳过，包含真实 Uvicorn 冒烟测试。警告来自现有 Starlette TestClient 的 httpx 弃用提示。
- 有数据的 `0001` 库升级后，旧事件默认 `fallback`，已有片段的哨声外键在升级与降级后均保留。数据库拒绝非法枚举及空值。
- 真实 16 秒双哨 MP4 上传后没有自动创建分析任务。基线检测器收到 `[(11, 15)]`，只命中 13 秒附近的哨声并保存记忆标签。双向定界只请求选中事件，SSE 到达 `completed`，只生成该事件的 MP4 和 JPEG，未选中的 3 秒事件保持原值。
- VLM 测试注入联合响应，验证仅一次调用、记录台参数透传、非法起点回退和凭据不入配置、任务记录或响应。未访问外部端点。

## ③ 与工单的差异或已知边界

- SQLite 迁移使用 Alembic batch 的原地加列和删除列，避免重建父表时触发已有外键的 `ON DELETE SET NULL`。
- 默认按需，显式上传表单开关和以前已保存的偏好继续有效。具备 `search_windows` 能力的检测器局部解码，旧检测器才使用全片结果过滤。
- 原哨声事件保留来源批次。定界任务单独记录选中 ID、处理数、出片数及失败数，重连可读取持久化进度。推理期间若边界已被人工修改，后台跳过该事件。无有效 AI 证据时分别标记 `fallback`。
- `vlm_configured` 表示环境密钥、端点及模型均已配置，不验证端点可达性。真实录像、生产姿态权重与外部 VLM 仍需联合验收。

## ④ 遗留阻塞项

无。
