# 多模态判罚 Agent 与 Harness 自进化平台 窗口清单（`feat/agent-eval-harness`）

> 规则：本特性为全栈特性（适用 `multi-window-orchestrator` 全栈模式）：Gemini `AGT-00` 负责架构、契约冻结、前端可观测看板与全量验收；Codex `AGT-01`、`AGT-02` 严格按独占写边界零冲突并行实施后端。

## 窗口分工总表

| 窗口编号与名称 | 平台 | 职责与独占写边界 | 当前状态 |
|---|---|---|---|
| **`AGT-00 \| 多模态Agent与Harness自进化总控`** | Gemini | 架构与接口契约冻结、拆单验收、前端 `/agent-eval` Trace/Badcase/A/B 看板与复盘抽屉集成（独占 `frontend/`、`docs/features/agent-eval-harness/`） | `✅ 已验收` |
| **`AGT-01 \| 多模态Agent、RAG与Trace后端`** | Codex | FIBA 规则库 RAG、4 个原子工具编排、离线 Mock / 真实 VLM 双后端执行器与 JSONL Trace 可观测日志（独占 `backend/app/agent/`、`tests/test_agent_runtime.py`、`docs/features/agent-eval-harness/reports/AGT_WO_001_REPORT.md`） | `✅ 已验收` |
| **`AGT-02 \| 评测Harness、Badcase与自进化API`** | Codex | 离线基准评测引擎、Badcase 自动聚类归因、策略 A/B 对比与防退化准入门禁及 `/api/agent/*` + `/api/eval-harness/*` 路由（独占 `backend/app/eval_harness/`、`backend/app/schemas/agent_eval.py`、`backend/app/api/agent_eval.py`、`backend/app/api/router.py`（仅新增注册 `agent_eval.router`）、`tests/test_eval_harness_evolve.py`、`docs/features/agent-eval-harness/reports/AGT_WO_002_REPORT.md`） | `✅ 已验收` |

## 特性工单进度（`docs/features/agent-eval-harness/work-orders/`）

| 工单编号 | 承接窗口 | 目标 | 状态 |
|---|---|---|---|
| `AGT-WO-001` | `AGT-01` | FIBA 规则 RAG + 4 原子工具多模态 Agent 执行器 + 结构化 JSONL Trace | `✅ 已验收` |
| `AGT-WO-002` | `AGT-02` | 离线评测 Harness + Badcase 自动归因 + 策略自进化 A/B 准入引擎与 REST API | `✅ 已验收` |
| `AGT-WO-003` | `AGT-00` | 前端 `/agent-eval` Trace 透视、Badcase 分布与 A/B 准入看板 + 复盘抽屉 Agent 入口 | `✅ 已验收` |
