# AGT-WO-002：离线评测 Harness + Badcase 自动归因 + 策略自进化 A/B 准入引擎与 REST API

- **所属分支**：`feat/agent-eval-harness`（严禁切到或提交到 `main`）
- **承接窗口**：Codex `AGT-02`
- **参考契约**：`docs/features/agent-eval-harness/SPEC.md`（已冻结）
- **独占写边界**：
  - `backend/app/eval_harness/`（全部新增文件：`__init__.py`、`dataset.py`、`metrics.py`、`badcase.py`、`evolve.py`、`store.py`）
  - `backend/app/schemas/agent_eval.py`
  - `backend/app/api/agent_eval.py`
  - `backend/app/api/router.py`（仅允许新增 `agent_eval` 路由注册，严禁改动已有路由）
  - `tests/test_eval_harness_evolve.py`
  - `docs/features/agent-eval-harness/reports/AGT_WO_002_REPORT.md`
  - **严禁触碰**：`frontend/`、`backend/app/agent/`、`tests/test_agent_runtime.py` 及无关旧测试。

## 1. 业务目标
构建评测 Harness、Badcase 自动挖掘聚类归因与策略自进化 A/B 准入门禁引擎，并对外暴露 `/api/agent/*` 与 `/api/eval-harness/*` 全套 REST API。

## 2. 冻结契约与实现要求

### 2.1 并行解耦约定（重要）
你与 `AGT-01`（负责 `backend/app/agent/`）并行开发：
- 严禁在 `backend/app/agent/` 下创建或修改任何文件。
- 在 `backend/app/eval_harness/evolve.py` 与 `backend/app/api/agent_eval.py` 中，通过延迟导入调用 `SPEC.md` 第 3 节冻结的 `app.agent` 接口（`run_agent_analysis`, `TraceStore`, `FibaRuleRag`）。
- `eval_harness` 核心执行函数支持注入 `analyze_fn: Callable[[dict], dict] | None = None` 与 `valid_rule_ids: set[str] | None = None`，默认绑定 `app.agent`；这样即便在 `AGT-01` 尚未提交时，你的单元测试也能通过注入确定性 stub 完整跑通并验证所有指标、Badcase 归因、准入门禁与 API 路由契约；若 `app.agent` 已在工作区就绪，则一并覆盖真实联调测试。

### 2.2 `backend/app/eval_harness/` 核心子模块
1. **`dataset.py`（离线基准集加载与导出）**：
   - 内置 `>= 8` 条结构化篮球判罚基准样本（覆盖掩护、阻挡、撞人、违体、走步、干扰球、侵人犯规、正常对抗，其中标记 `is_critical: bool` 关键回归子集至少 3 条），每条含：`sample_id`, `clip_id`, `media_id`, `event_id`, `gt_start_sec`, `gt_end_sec`, `whistle_time_sec`, `gt_call`, `expected_rule_ids`, `query_hint`, `is_critical`。
   - `load_benchmark_samples(dataset_source: str, *, db=None, custom_samples=None) -> tuple[list[dict], str]`：
     - `"db"`：从 SQLite `clips` + `reviews` + `whistle_events` 导出已复盘校准样本；
     - `"builtin"`：返回内置基准集；
     - `"builtin_or_db"`：优先从 SQLite 导出，若数据库样本不足 4 条则使用内置基准集；
     - `"custom"`：使用请求传入的 `custom_samples`（为空时抛出 `ValueError` → API 返回 422）。
2. **`metrics.py`（统一指标计算）**：
   - 计算单样本与全量聚合指标：
     - `mae_start_sec`（起点绝对误差均值）、`mae_end_sec`（终点绝对误差均值）；
     - `mean_iou`（1D 时间区间交并比 `intersection / union`，范围 `[0, 1]`）；
     - `call_f1`（多类别宏平均或微平均 F1，与命中率一致且处理零除）；
     - `rule_grounding_rate`（预测引用条款均合法且至少命中 1 条有效 FIBA 规则的样本占比）；
     - `avg_latency_ms`、`avg_tokens`。
3. **`badcase.py`（Badcase 自动挖掘与聚类归因）**：
   - 对每条评测样本自动判定是否命中失败模式（多标签，取最高优先级作为 `primary_mode`）：
     - `tool_timeout_or_error`：Trace `steps` 中存在 `status == "error"` 或 `status == "failed"`；
     - `rule_hallucination`：存在不在有效 FIBA 规则库内的 `rule_id`，或 `cited_rules` 为空；
     - `call_misclassification`：`predicted_call != gt_call`；
     - `boundary_drift_start`：`|pred_start - gt_start| > 1.5`；
     - `boundary_drift_end`：`|pred_end - gt_end| > 1.5`；
     - `low_confidence_fallback`：`confidence < 0.55` 或 `status == "fallback"`。
   - 输出 `badcase_summary`（`total_badcases`, `badcase_rate`, `failure_modes[]` 按 `count` 降序含 `mode`, `label`, `count`, `ratio`, `sample_ids`）以及 `badcases[]` 明细（含针对性中文改进建议 `summary`）。
4. **`evolve.py`（A/B 策略对比与防退化准入门禁）**：
   - 运行 `baseline_strategy` 与可选 `candidate_strategy`（在同一基准集上成对运行）；
   - 计算 `metric_deltas`（`candidate - baseline`）；
   - **防退化准入门禁（Promotion Gate）**：
     - 无 `candidate_strategy` 时判定 `BASELINE_ONLY`；
     - 检查关键回归子集（`is_critical=True`）：若任一关键样本出现 `iou` 下降 `> 0.05`、或原判罚正确变为错误、或新增 `rule_hallucination`，记入 `regressions[]` 并递增 `critical_regression_count`；
     - 仅当 `critical_regression_count <= gate_config.max_critical_regressions` 且全量核心指标满足净提升（`mean_iou_delta >= min_iou_delta` 且 `call_f1_delta >= min_call_f1_delta` 且 `rule_grounding_delta >= min_rule_grounding_delta` 且至少一项核心指标严格提升）时判定 `PROMOTED`，否则判定 `REJECTED` 并返回清晰中文 `reason` 与 `regressions[]` 明细。
5. **`store.py`（评测记录持久化）**：
   - 落盘至 `{settings.data_dir}/eval_harness/runs.jsonl`（线程安全，UTF-8 JSONL），提供 `append`、`list_runs(limit, offset)`（倒序摘要）与 `get_run(run_id)`。

### 2.3 `backend/app/schemas/agent_eval.py` & `backend/app/api/agent_eval.py` & `router.py`
严格按照 `SPEC.md` 第 4 节冻结契约实现 6 个 REST 端点：
1. `POST /api/agent/analyze-clip`（若传入 `clip_id`，自动查询 DB 补齐 `media_id`/`event_id`/`start_sec`/`end_sec`/`whistle_time_sec`；查无 `clip_id` 且无 `media_id` 返回 404）
2. `GET /api/agent/traces`（支持 `limit`, `offset`, `clip_id`, `strategy_id`, `status`）
3. `GET /api/agent/traces/{trace_id}`（不存在返回 404）
4. `POST /api/eval-harness/run`
5. `GET /api/eval-harness/runs`（支持 `limit`, `offset`）
6. `GET /api/eval-harness/runs/{run_id}`（不存在返回 404）

在 `backend/app/api/router.py` 中注册 `agent_eval.router`。

## 3. 测试与交付门槛
1. 新增 `tests/test_eval_harness_evolve.py`（使用 `tmp_path` 与 `client` fixture 隔离）：
   - 指标计算单测（`MAE_start` / `MAE_end` / `IoU` / `call_f1` / `rule_grounding_rate`）；
   - Badcase 6 类失败模式自动归因与聚类排序测试；
   - 策略自进化 A/B 准入门禁测试：
     - 场景 A：Candidate 净提升且关键回归子集零退化 → `PROMOTED`；
     - 场景 B：Candidate 均值微升但关键回归样本退化 → `REJECTED` 且 `regressions` 非空；
     - 场景 C：仅运行 Baseline → `BASELINE_ONLY`；
   - 全部 6 个 REST API 端点测试（含 404 / 422 边界与 JSONL 持久化查询）。
2. 使用项目 `.venv` 执行全量后端测试：
   `.\.venv\Scripts\python.exe -m pytest -q`（零失败、零未预期跳过）。
3. 输出精简交付报告 `docs/features/agent-eval-harness/reports/AGT_WO_002_REPORT.md`，并在回复末尾附「✅ 本窗口任务已完成 · 下一步指引」交接卡片。
