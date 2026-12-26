# 特性验收报告：`feat/whistle-analytics`（`ACCEPT_ANA`）

- **特性分支**：`feat/whistle-analytics`
- **验收窗口**：`ANA-00 | 哨音分析与分节统计总控`
- **验收结论**：✅ **通过**（后端全量 559 passed / 167 subtests passed / 0 failed / 0 skipped；前端 10 文件 63/63 passed、`tsc --noEmit` 0 错误、`vite build` 成功）

---

## 1. 工单完成与边界核验

| 工单 | 承接窗口 | 状态 | 核心交付 |
|---|---|---|---|
| `ANA-WO-001` | `ANA-01` (Codex) | ✅ 已验收 | Alembic `0007`（`whistle_type`、`whistle_duration_sec`、`period_markers_json`）+ 存量回填、短/长/双哨分类与人工修正、`POST /api/media/{id}/no-call`、`GET /api/matches/{id}/whistle-analytics`、检索/概览/导出扩展、训练集排除 `no_call` 与单场简报升级 |
| `ANA-WO-002` | `ANA-00` (Gemini) | ✅ 已验收 | 工作台一键标节次（`Q1–Q4/OT`）、快捷键 `N` 标漏哨、短/长/双/漏哨徽章与人工修正、比赛详情页分节鸣哨统计看板与漏哨清单、复盘库「漏哨」筛选芯片与筛选器 |

---

## 2. 遗留断言同步记录（`ANA-00` 统一处理）

按 `ANA_WO_001_REPORT.md` 列明的 9 项旧断言，已在 `ANA-00` 同步至 `0007` 新契约：
- Alembic 最新版本预期从 `0006` 更新为 `0007`：`backend/tests/test_media_link_import.py`、`tests/test_schema_and_seed.py`、`tests/test_targeted_search_and_end_api.py`
- `WhistleEventOut` 字段集合增加 `whistle_type`、`whistle_duration_sec`：`tests/test_analysis_and_clips_api.py`
- `MediaFileOut` 字段集合增加 `period_markers`：`tests/test_media_api.py`
- `WhistleEventBrief` 字段集合增加 `whistle_type`：`tests/test_reviews_search_export_api.py`
- `StatsOverviewOut` 返回值增加 `no_call_clip_count`：`tests/test_stats_api.py`

---

## 3. 全量验证命令与结果

1. **后端全量测试**（`$env:PYTHONUTF8='1'`，`backend\.venv\Scripts\python.exe -m pytest --basetemp .pytest_tmp_ana -p no:cacheprovider -q --tb=short --disable-warnings`）：
   - 结果：`559 passed, 1 warning, 167 subtests passed in 186.49s`（0 失败，0 跳过），临时目录已清理。
2. **前端类型检查、单元测试与构建**（`frontend/` 下 `npx tsc --noEmit`、`npx vitest run`、`npx vite build`）：
   - `tsc --noEmit`：0 错误。
   - `vitest run`：`Test Files 10 passed (10)`, `Tests 63 passed (63)`。
   - `vite build`：成功输出 `dist/` 产物。

---

## 4. 下一步发版建议

可在确认工作区提交后合入 `main` 并打 `v2.1.0` 标签。
