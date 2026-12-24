# 哨音分析与分节统计 窗口清单（`feat/whistle-analytics`）

> 规则：本特性下所有窗口共用 `feat/whistle-analytics` 分支与本机 `.venv` / `node_modules`，通过独占写边界零冲突并行。验收通过后优先合入 `main`。

## 窗口分工总表

| 窗口编号与名称 | 平台 | 职责与独占写边界 | 状态 |
|---|---|---|---|
| **`ANA-00 \| 哨音分析与分节统计总控`** | Gemini | 契约冻结、工单签发、前端全套交互与可视化、全量验收与合入 `main`（独占 `frontend/`、`docs/features/whistle-analytics/`） | `待开启（新开窗口接手）` |
| **`ANA-01 \| 哨音分类与分节统计后端`** | Codex | Alembic `0007`（`whistle_type`/`whistle_duration_sec`/`period_markers_json`）、双/长/短哨自动分类、单场分析 API、漏哨快捷建片、训练导出排除 `no_call` 与 HTML/PDF 简报增强（独占 `backend/` 与新增后端测试） | `待 ANA-00 签发` |

## 工单进度（`docs/features/whistle-analytics/work-orders/`）

| 工单编号 | 承接窗口 | 目标 | 状态 |
|---|---|---|---|
| `ANA-WO-001` | `ANA-01` | Alembic `0007` + 双/长/短哨分类 + 节次分界与单场统计 API + 漏哨建片与简报升级 | `待 ANA-00 签发` |
| `ANA-WO-002` | `ANA-00` | 工作台一键标节次/标漏哨（`N`）、短/长/双哨徽章与人工修正、比赛详情页分节统计看板与复盘库「漏哨」筛选 | `待 ANA-00 实施` |
