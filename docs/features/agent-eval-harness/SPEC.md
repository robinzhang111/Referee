# 多模态判罚复盘 Agent 与 Harness 自进化评测平台规格书（SPEC）

- **所属分支**：`feat/agent-eval-harness`（基于 `main` `v2.0.0` 独立开发，验收后合入 `main`）
- **特性总控窗口**：`[Gemini] AGT-00 | 多模态Agent与Harness自进化总控`（全栈模式：Gemini 管架构、契约冻结、前端可观测看板与验收；Codex 管后端 Agent/RAG/Harness 实现与单测）
- **契约状态**：`🔒 已冻结（Wave 1）`
- **核心定位**：打造面向视频/多模态场景的「Agent 从 0 到 1 编排 + FIBA 规则 RAG + 全链路 Trace 可观测 + Badcase 自动挖掘归因 + Harness 自进化 A/B 准入闭环」平台能力。

---

## 1. 总体闭环架构

```text
[视频片段 + 哨声事件] ──▶ [多模态判罚复盘 Agent (Tool Calling + FIBA RAG)] ──▶ [JSONL 全链路 Trace 可观测]
                                              │                                         │
                                              ▼                                         ▼
[策略配置库 (Prompt/抽帧)] ◀── 准入晋级/拦截 ── [Harness 自进化 A/B 回归引擎] ◀── [Badcase 自动挖掘与聚类归因]
```

### 持久化与测试隔离规范
- 所有新增持久化均落在 `settings.data_dir` 下（零 Alembic 迁移侵入，天然与 `pytest` `tmp_path` + `DATA_DIR` 隔离）：
  - Agent Trace 日志：`{data_dir}/agent_traces/traces.jsonl`（UTF-8 JSONL，线程安全追加）
  - Harness 评测记录：`{data_dir}/eval_harness/runs.jsonl`（UTF-8 JSONL，线程安全追加）
- 严禁修改或覆盖原始录像/录音/记录表文件；严禁在日志或 Trace 中输出 `VLM_API_KEY`。

---

## 2. 冻结枚举与共享常量

- `AgentBackendMode`：`"mock"` | `"vlm"`（默认 `"mock"`，离线零密钥可 100% 确定性运行）
- `ToolName`：`"sample_frames"` | `"zoom_contact_region"` | `"get_whistle_acoustic_meta"` | `"search_fiba_rules"`
- `AgentRunStatus`：`"completed"` | `"fallback"` | `"failed"`
- `StepStatus`：`"ok"` | `"error"`
- `CallCategory`（判罚类别）：
  - `"personal_foul"`（侵人犯规）
  - `"blocking_foul"`（阻挡犯规）
  - `"charging_foul"`（带球撞人）
  - `"unsportsmanlike_foul"`（违体犯规）
  - `"traveling"`（走步违例）
  - `"goaltending"`（干扰球违例）
  - `"illegal_screen"`（非法掩护）
  - `"out_of_bounds"`（出界违例）
  - `"no_call"`（不宣判/正常对抗）
  - `"other"`（其他判罚）
- `BadcaseFailureMode`（失败模式）：
  - `"boundary_drift_start"`（起点边界漂移，`|pred_start - gt_start| > 1.5s`）
  - `"boundary_drift_end"`（终点边界漂移，`|pred_end - gt_end| > 1.5s`）
  - `"tool_timeout_or_error"`（工具执行超时或报错）
  - `"rule_hallucination"`（引用不存在的 FIBA 条款或规则未命中）
  - `"low_confidence_fallback"`（置信度 `< 0.55` 或触发兜底回退）
  - `"call_misclassification"`（判罚类别预测错误）
- `PromotionDecision`：`"PROMOTED"` | `"REJECTED"` | `"BASELINE_ONLY"`

---

## 3. 冻结后端内部模块契约（`backend/app/agent/`，归属 `AGT-01`）

`backend/app/agent/__init__.py` 必须导出以下符号，供 `AGT-02`（`backend/app/eval_harness/` 与 `backend/app/api/agent_eval.py`）稳定调用：

1. **`FibaRuleRag`**（`backend/app/agent/fiba_rag.py`）：
   - 内置 `>= 18` 条结构化中文 FIBA 篮球规则条款（含 `rule_id` 如 `"FIBA-33.1"`、`article_no`、`title`、`category`、`summary`、`key_criteria`、`keywords`）。
   - 离线混合检索（中文字符 2-gram + 关键词分词 BM25/TF-IDF，零重型依赖，支持可选自定义 `embed_fn` 钩子）。
   - 方法：
     - `search(query: str, top_k: int = 3) -> list[dict]`，每项含 `{rule_id, article_no, title, category, score, snippet, key_criteria}`；
     - `has_rule(rule_id: str) -> bool`；
     - `all_rule_ids() -> set[str]`。
2. **4 个原子工具**（`backend/app/agent/tools.py`），统一返回 `{ok: bool, data: dict, summary: str, error_code: str | None, error_message: str | None}`：
   - `sample_frames(media_id: str, start_sec: float, end_sec: float, fps: float = 1.0, *, db=None, settings=None) -> dict`
   - `zoom_contact_region(media_id: str, time_sec: float, bbox: list[float], *, db=None, settings=None) -> dict`
   - `get_whistle_acoustic_meta(event_id: str | None, *, db=None, fallback_whistle_sec: float | None = None) -> dict`
   - `search_fiba_rules(query: str, top_k: int = 3, *, rag: FibaRuleRag | None = None) -> dict`
3. **`TraceStore`**（`backend/app/agent/trace.py`）：
   - `TraceStore(trace_path: Path)`：
     - `append(record: dict) -> dict`
     - `list_traces(limit: int = 50, offset: int = 0, clip_id: str | None = None, strategy_id: str | None = None, status: str | None = None) -> tuple[list[dict], int]`（按创建时间倒序）
     - `get_trace(trace_id: str) -> dict | None`
4. **`AgentRunner` & `run_agent_analysis`**（`backend/app/agent/runner.py`）：
   - `AgentRunner(settings=None, rag=None, trace_store=None, http_send=None)`
   - `run_agent_analysis(payload: dict, *, db=None, settings=None, http_send=None) -> dict`
   - 返回字典结构必须严格对齐第 4 节 `POST /api/agent/analyze-clip` 响应体。
   - **策略参数敏感性（供 Harness A/B 自进化测试）**：在 `mock` 模式下，策略的 `sample_fps`、`max_tool_steps`、`rag_top_k`、`prompt_version` 必须对预测边界精度、规则引用完整度、延迟和 Token 估算产生确定且合理的物理影响（例如更高 `sample_fps` 降低起止边界误差但略增延迟/Token；过小 `max_tool_steps` 如 `<= 2` 可能跳过局部放大或规则检索导致降级；`rag_top_k=0` 会触发规则未命中）。

---

## 4. 冻结 REST API 契约（`/api/agent/*` 与 `/api/eval-harness/*`，归属 `AGT-02`）

所有接口挂载于 `backend/app/api/router.py`（前缀 `/api`），Pydantic v2 Schema 定义于 `backend/app/schemas/agent_eval.py`，路由实现于 `backend/app/api/agent_eval.py`。

### 4.1 `POST /api/agent/analyze-clip`
触发单条片段多模态 Agent 辅助研判并落盘 JSONL Trace。

- **Request Body (`AgentAnalyzeRequest`)**：
  ```json
  {
    "clip_id": "clip-1",
    "media_id": "media-1",
    "event_id": "evt-1",
    "start_sec": 8.0,
    "end_sec": 23.0,
    "whistle_time_sec": 20.0,
    "query_hint": "进攻方移动掩护撞倒防守队员",
    "backend_mode": "mock",
    "strategy": {
      "strategy_id": "baseline_v1",
      "prompt_version": "v1_concise",
      "sample_fps": 1.0,
      "max_tool_steps": 6,
      "rag_top_k": 3
    }
  }
  ```
  - 校验规则：`clip_id` 与 `(media_id, start_sec, end_sec)` 至少提供其一；若传入 `clip_id` 且存在于数据库，自动补齐 `media_id`、`event_id`、`start_sec`、`end_sec`、`whistle_time_sec`；若 `clip_id` 不存在且未提供 `media_id` 则返回 `404`。
- **Response (`AgentAnalyzeResponse`, 200 OK)**：
  ```json
  {
    "trace_id": "trc_20261226_001",
    "clip_id": "clip-1",
    "media_id": "media-1",
    "event_id": "evt-1",
    "backend_mode": "mock",
    "strategy_id": "baseline_v1",
    "status": "completed",
    "suggested_start_sec": 8.2,
    "suggested_end_sec": 22.8,
    "predicted_call": "illegal_screen",
    "predicted_call_label": "非法掩护",
    "confidence": 0.86,
    "cited_rules": [
      {
        "rule_id": "FIBA-33.7",
        "article_no": "第33.7条",
        "title": "掩护：合法与非法",
        "category": "犯规",
        "score": 0.91,
        "snippet": "掩护队员在发生接触时必须保持静止（双脚着地）..."
      }
    ],
    "reasoning_zh": "经粗采样与接触区局部放大研判，进攻方掩护队员在身体接触瞬间仍有横向移动，符合 FIBA 第33.7条非法掩护要件。",
    "total_latency_ms": 42,
    "estimated_tokens": 680,
    "steps": [
      {
        "step_index": 1,
        "tool_name": "get_whistle_acoustic_meta",
        "args_summary": "{\"event_id\": \"evt-1\"}",
        "result_summary": "whistle_time_sec=20.0, confidence=0.92",
        "latency_ms": 4,
        "estimated_tokens": 110,
        "retries": 0,
        "status": "ok",
        "error_code": null
      }
    ],
    "created_at": "2026-12-26T12:00:00+00:00"
  }
  ```

### 4.2 `GET /api/agent/traces`
查询 Trace 摘要列表（按 `created_at` 倒序）。
- **Query Params**：`limit: int = 50` (`1..200`)、`offset: int = 0` (`>=0`)、`clip_id?: str`、`strategy_id?: str`、`status?: str`
- **Response (`AgentTraceListResponse`, 200 OK)**：
  ```json
  {
    "items": [
      {
        "trace_id": "trc_20261226_001",
        "clip_id": "clip-1",
        "media_id": "media-1",
        "backend_mode": "mock",
        "strategy_id": "baseline_v1",
        "status": "completed",
        "predicted_call": "illegal_screen",
        "predicted_call_label": "非法掩护",
        "confidence": 0.86,
        "step_count": 4,
        "cited_rule_ids": ["FIBA-33.7"],
        "total_latency_ms": 42,
        "estimated_tokens": 680,
        "created_at": "2026-12-26T12:00:00+00:00"
      }
    ],
    "total": 1
  }
  ```

### 4.3 `GET /api/agent/traces/{trace_id}`
- **Response**：完整 `AgentAnalyzeResponse`（200 OK）；不存在时返回 `404`。

### 4.4 `POST /api/eval-harness/run`
执行离线基准评测、Badcase 自动挖掘归因以及可选的 Baseline vs Candidate 策略自进化 A/B 准入判定。

- **Request Body (`EvalHarnessRunRequest`)**：
  ```json
  {
    "run_name": "策略自进化 A/B 回归 #1",
    "dataset_source": "builtin_or_db",
    "custom_samples": null,
    "backend_mode": "mock",
    "baseline_strategy": {
      "strategy_id": "baseline_v1",
      "prompt_version": "v1_concise",
      "sample_fps": 1.0,
      "max_tool_steps": 4,
      "rag_top_k": 2
    },
    "candidate_strategy": {
      "strategy_id": "candidate_dense_v2",
      "prompt_version": "v2_rule_grounded",
      "sample_fps": 2.0,
      "max_tool_steps": 6,
      "rag_top_k": 4
    },
    "gate_config": {
      "min_iou_delta": 0.01,
      "min_call_f1_delta": 0.0,
      "min_rule_grounding_delta": 0.0,
      "max_critical_regressions": 0
    }
  }
  ```
  - `dataset_source`：`"builtin_or_db"`（优先从 SQLite 已校准片段导出，不足时自动补齐内置基准集）| `"db"` | `"builtin"` | `"custom"`（使用 `custom_samples`）。
- **Response (`EvalHarnessRunDetail`, 200 OK)**：
  ```json
  {
    "run_id": "eval_20261226_001",
    "run_name": "策略自进化 A/B 回归 #1",
    "dataset_source": "builtin",
    "sample_count": 8,
    "backend_mode": "mock",
    "baseline_strategy": { "strategy_id": "baseline_v1", "prompt_version": "v1_concise", "sample_fps": 1.0, "max_tool_steps": 4, "rag_top_k": 2 },
    "candidate_strategy": { "strategy_id": "candidate_dense_v2", "prompt_version": "v2_rule_grounded", "sample_fps": 2.0, "max_tool_steps": 6, "rag_top_k": 4 },
    "baseline_metrics": {
      "mae_start_sec": 1.15,
      "mae_end_sec": 0.92,
      "mean_iou": 0.78,
      "call_f1": 0.75,
      "rule_grounding_rate": 0.88,
      "avg_latency_ms": 38.5,
      "avg_tokens": 540.0
    },
    "candidate_metrics": {
      "mae_start_sec": 0.70,
      "mae_end_sec": 0.60,
      "mean_iou": 0.89,
      "call_f1": 0.88,
      "rule_grounding_rate": 1.0,
      "avg_latency_ms": 46.5,
      "avg_tokens": 660.0
    },
    "metric_deltas": {
      "mae_start_sec": -0.45,
      "mae_end_sec": -0.32,
      "mean_iou": 0.11,
      "call_f1": 0.13,
      "rule_grounding_rate": 0.12,
      "avg_latency_ms": 8.0,
      "avg_tokens": 120.0
    },
    "promotion": {
      "decision": "PROMOTED",
      "reason": "全量核心指标净提升且关键回归子集零退化",
      "net_improved": true,
      "critical_regression_count": 0,
      "regressions": []
    },
    "badcase_summary": {
      "total_badcases": 2,
      "badcase_rate": 0.25,
      "failure_modes": [
        {
          "mode": "boundary_drift_start",
          "label": "起点边界漂移",
          "count": 1,
          "ratio": 0.5,
          "sample_ids": ["s_02"]
        }
      ]
    },
    "badcases": [
      {
        "sample_id": "s_02",
        "clip_id": "clip-2",
        "trace_id": "trc_20261226_002",
        "strategy_id": "baseline_v1",
        "failure_modes": ["boundary_drift_start"],
        "primary_mode": "boundary_drift_start",
        "gt_start_sec": 10.0,
        "pred_start_sec": 12.1,
        "gt_end_sec": 22.0,
        "pred_end_sec": 22.3,
        "iou": 0.81,
        "gt_call": "blocking_foul",
        "pred_call": "blocking_foul",
        "confidence": 0.72,
        "summary": "起点漂移 2.10s，建议提升采样帧率至 2.0fps"
      }
    ],
    "created_at": "2026-12-26T12:00:00+00:00"
  }
  ```

### 4.5 `GET /api/eval-harness/runs` & `GET /api/eval-harness/runs/{run_id}`
- `GET /api/eval-harness/runs?limit=50&offset=0` 返回 `EvalHarnessRunListResponse`（`{items: EvalHarnessRunSummary[], total: int}`，倒序）。
- `GET /api/eval-harness/runs/{run_id}` 返回完整 `EvalHarnessRunDetail`（不存在返回 `404`）。

---

## 5. 前端可观测与自进化看板（`frontend/`，归属 `AGT-00`）

1. 新增路由 `/agent-eval` 并接入左侧边栏（位于「核心工作区」或「档案与管理」下方，命名为 `Agent 评测台`）：
   - **Tab / 区域 1：Agent Trace 链路透视**：左侧 Trace 列表（支持按状态/策略筛选 + 一键触发快速研判），右侧时间轴卡片展示每步 Tool Calling、入参/出参摘要、耗时 ms、Token 消耗、引用 FIBA 规则徽章与中文判罚依据；
   - **Tab / 区域 2：Badcase 聚类分布与明细**：失败模式占比卡片 + 点击模式过滤对应 Badcase 样本 + 一键跳转查看关联 Trace；
   - **Tab / 区域 3：Harness 自进化 A/B 对比面板**：策略参数配置表单 + 一键运行 A/B 回归 + Baseline vs Candidate 指标对比表（带红绿涨跌差值）+ 准入状态徽章（`已晋级 PROMOTED` / `已拦截 REJECTED` / `仅基线 BASELINE_ONLY`）+ 退化样本明细列表。
2. 在 `ReviewDrawer.tsx` 复盘抽屉新增「运行多模态 Agent 辅助研判」按钮：
   - 调用 `POST /api/agent/analyze-clip`，展示建议起止边界、初步判罚归因、引用 FIBA 条款、置信度与查看完整 Trace 链接，并支持一键采纳建议摘要写入复盘表单。
