# ANA-WO-001 后端交付报告

## 改动与新增文件

- `backend/alembic/versions/` 下的 `0007_whistle_analytics.py`
- `backend/app/api/` 下的 `matches.py`、`media.py`、`reports.py`、`reviews.py`
- `backend/app/db/` 下的 `models.py`
- `backend/app/schemas/` 下的 `analysis.py`、`analytics.py`、`media.py`、`review.py`、`stats.py`
- `backend/app/services/` 下的 `analysis_service.py`、`analytics_service.py`、`media_service.py`、`report_service.py`、`review_service.py`、`stats_service.py`、`training_export_service.py`
- `docs/features/whistle-analytics/reports/` 下的 `ANA_WO_001_REPORT.md`
- `tests/` 下的 `test_whistle_analytics.py`

## 执行与验证

在 `feat/whistle-analytics` 分支使用项目虚拟环境。测试通过 `tmp_path` 隔离数据库和素材。Windows 默认临时路径过长，最终使用仓库下随机生成的独立短路径作为 `$anaTemp`，测试结束后清理。

- `backend\.venv\Scripts\python.exe -m pytest --basetemp $anaTemp -p no:cacheprovider tests/test_whistle_analytics.py -q --tb=short --disable-warnings`，8 项全部通过。覆盖迁移回填与回滚、两条检测路径、人工修正、分节与统计、音视频漏哨切片、复盘失败回滚、检索与导出、训练集排除和简报。
- PowerShell 设置 `$env:PYTHONUTF8='1'` 后运行 `backend\.venv\Scripts\python.exe -m pytest --basetemp $anaTemp -p no:cacheprovider -q --tb=line --disable-warnings`，550 通过，9 失败，0 跳过，167 个子测试通过，1 条警告。UTF-8 模式消除了旧训练工具测试的 GBK 解码错误。
- 使用上述解释器在临时 SQLite 库迁移至 `0007`，Alembic `compare_metadata` 差异为空，`PRAGMA foreign_key_check` 返回空集。`git diff --check -- backend/app` 通过。

## 契约与已知边界

- 无关联片段的漏哨保留在清单，片段 ID 为 null。同一事件关联多个片段时，清单展示最新片段，判罚与裁判位置逐片段统计。
- 纯音频切片以所选时段的波形生成视频画面和缩略图。HTML 简报沿用浏览器打印为 PDF 的流程，已检查 HTML 内容，未人工检查 PDF 分页。

## 遗留阻塞

以下 9 项旧断言由 ANA-00 统一更新后复跑全量。旧测试均保留原文。

- Alembic 最新版本预期从 `0006` 更新为 `0007`。`backend/tests/test_media_link_import.py:184`、`tests/test_schema_and_seed.py:58`、`tests/test_targeted_search_and_end_api.py:80`
- 事件字段集合增加 `whistle_type`、`whistle_duration_sec`。`tests/test_analysis_and_clips_api.py:143`、`tests/test_analysis_and_clips_api.py:244`
- 素材字段集合增加 `period_markers`。`tests/test_media_api.py:83`
- 检索事件摘要增加 `whistle_type`。`tests/test_reviews_search_export_api.py:242`
- 概览返回值增加 `no_call_clip_count`。`tests/test_stats_api.py:49`、`tests/test_stats_api.py:61`
