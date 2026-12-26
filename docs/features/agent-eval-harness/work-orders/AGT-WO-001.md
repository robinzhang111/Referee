# AGT-WO-001：FIBA 规则 RAG + 4 原子工具多模态 Agent 执行器 + 结构化 JSONL Trace

- **所属分支**：`feat/agent-eval-harness`（严禁切到或提交到 `main`）
- **承接窗口**：Codex `AGT-01`
- **参考契约**：`docs/features/agent-eval-harness/SPEC.md`（已冻结）
- **独占写边界**：
  - `backend/app/agent/`（全部新增文件：`__init__.py`、`fiba_rag.py`、`tools.py`、`trace.py`、`runner.py`）
  - `tests/test_agent_runtime.py`
  - `docs/features/agent-eval-harness/reports/AGT_WO_001_REPORT.md`
  - **严禁触碰**：`frontend/`、`backend/app/eval_harness/`、`backend/app/schemas/agent_eval.py`、`backend/app/api/`、`tests/test_eval_harness_evolve.py` 及无关旧测试。

## 1. 业务目标
构建多模态判罚复盘 Agent 核心运行时：内置零重型依赖的中文 FIBA 篮球规则 RAG 知识库，编排 4 个标准化原子工具（粗采样帧、局部接触区放大、哨声声学元数据读取、FIBA 规则检索），提供离线确定性 `mock` 与 OpenAI-Compatible `vlm` 双后端执行器，并将每次推理的完整工具调用链路以结构化 JSONL Trace 落盘可观测。

## 2. 冻结契约与实现要求

### 2.1 `backend/app/agent/fiba_rag.py`
1. 内置 `>= 18` 条真实 FIBA 篮球规则中文结构化条目，每条包含：
   - `rule_id`（如 `"FIBA-33.1"`, `"FIBA-33.2"`, `"FIBA-33.3"`, `"FIBA-33.4"`, `"FIBA-33.7"`, `"FIBA-34"`, `"FIBA-35"`, `"FIBA-36"`, `"FIBA-37"`, `"FIBA-25"`, `"FIBA-24"`, `"FIBA-26"`, `"FIBA-29"`, `"FIBA-30"`, `"FIBA-31"`, `"FIBA-15"`, `"FIBA-23"`, `"FIBA-43"`）
   - `article_no`（如 `"第33.7条"`）、`title`、`category`（`"犯规"` / `"违例"` / `"基本原则"`）、`summary`、`key_criteria`（`list[str]`）、`keywords`（`list[str]`）。
2. 实现离线混合检索类 `FibaRuleRag`：
   - 仅依赖 Python 标准库（中文字符 2-gram + 关键词分词 + BM25/TF-IDF 加权），并预留可选 `embed_fn: Callable[[str], Sequence[float]] | None = None` 扩展钩子；
   - `search(query: str, top_k: int = 3) -> list[dict]`：返回按 `score` 降序的列表，每项字段为 `{rule_id, article_no, title, category, score, snippet, key_criteria}`；`top_k <= 0` 返回空列表；
   - `has_rule(rule_id: str) -> bool` 与 `all_rule_ids() -> set[str]`。

### 2.2 `backend/app/agent/tools.py`
实现 4 个原子工具，统一返回 `{ok: bool, data: dict, summary: str, error_code: str | None, error_message: str | None}`：
1. `sample_frames(media_id: str, start_sec: float, end_sec: float, fps: float = 1.0, *, db=None, settings=None) -> dict`：
   - 参数校验：`end_sec > start_sec`、`0.1 <= fps <= 10.0`，非法参数返回 `ok=False, error_code="INVALID_ARGS"`；
   - 返回采样帧列表 `frames: [{frame_index, timestamp_sec, motion_score, caption_hint}]`（若存在真实媒体且配置可用可读取元数据，离线/缺失文件时确定性生成元数据帧序列，绝不崩溃）。
2. `zoom_contact_region(media_id: str, time_sec: float, bbox: list[float], *, db=None, settings=None) -> dict`：
   - 校验 `bbox` 为 4 元素归一化坐标 `[x1, y1, x2, y2]` 且 `0 <= x1 < x2 <= 1, 0 <= y1 < y2 <= 1`；
   - 返回局部高清裁剪元数据与接触区聚焦摘要。
3. `get_whistle_acoustic_meta(event_id: str | None, *, db=None, fallback_whistle_sec: float | None = None) -> dict`：
   - 若提供 `db` 与 `event_id` 且在 `whistle_events` 表查到记录，返回真实 `whistle_time_sec`、`confidence`、`start_source`、`end_source`、`evidence`；否则平滑降级到 `fallback_whistle_sec` 或默认声学元数据，标注 `source="fallback"`。
4. `search_fiba_rules(query: str, top_k: int = 3, *, rag: FibaRuleRag | None = None) -> dict`：
   - 调用 `FibaRuleRag.search(query, top_k)` 返回命中条款列表。

### 2.3 `backend/app/agent/trace.py`
实现 `TraceStore(trace_path: Path)`：
- 默认落盘路径：`settings.data_dir / "agent_traces" / "traces.jsonl"`；
- 使用 `threading.Lock` 保证并发写入安全，UTF-8 编码每行一条 JSON；
- `append(record: dict) -> dict`：自动创建父目录并追加一行；
- `list_traces(limit: int = 50, offset: int = 0, clip_id: str | None = None, strategy_id: str | None = None, status: str | None = None) -> tuple[list[dict], int]`：按 `created_at` 倒序返回 `(items, total)`，跳过损坏空行不崩溃；
- `get_trace(trace_id: str) -> dict | None`。

### 2.4 `backend/app/agent/runner.py` 与 `__init__.py`
1. 实现 `AgentRunner(settings=None, rag=None, trace_store=None, http_send=None)` 与顶层入口 `run_agent_analysis(payload: dict, *, db=None, settings=None, http_send=None) -> dict`：
   - 返回字典必须严格符合 `SPEC.md` 第 4.1 节 `AgentAnalyzeResponse` 全部字段（`trace_id`, `clip_id`, `media_id`, `event_id`, `backend_mode`, `strategy_id`, `status`, `suggested_start_sec`, `suggested_end_sec`, `predicted_call`, `predicted_call_label`, `confidence`, `cited_rules`, `reasoning_zh`, `total_latency_ms`, `estimated_tokens`, `steps`, `created_at`）。
   - `steps[]` 每步包含 `step_index`, `tool_name`, `args_summary`, `result_summary`, `latency_ms`, `estimated_tokens`, `retries`, `status`, `error_code`。
2. **双后端支持**：
   - `backend_mode="mock"`（默认）：确定性多步 Tool Calling 编排，按顺序执行声学元数据读取 → 粗采样帧 → 接触区放大 → FIBA 规则检索（受 `strategy.max_tool_steps` 限制）。
   - **策略参数敏感性（关键）**：
     - `sample_fps` 越高（如 `2.0` vs `1.0`），起止边界精度越高（更接近真实接触/进攻起点），但 `total_latency_ms` 和 `estimated_tokens` 略增；
     - `max_tool_steps` 过小（如 `<= 2`）会提前截断工具链，跳过放大或规则检索，导致 `status="fallback"` 与较低 `confidence`；
     - `rag_top_k == 0` 时不返回引用条款，`prompt_version="v2_rule_grounded"` 优先结合 `query_hint` 精确命中对应 FIBA 条款与判罚类别。
   - `backend_mode="vlm"`：读取环境变量 `VLM_API_KEY`、`VLM_BASE_URL`、`VLM_MODEL`，通过 OpenAI-Compatible `/chat/completions` 发起带 `tools` 定义的请求（支持注入 `http_send` 供单测）；若 `VLM_API_KEY` 缺失或请求异常，记录错误步骤并在返回中安全降级或抛出清晰错误，**严禁**在任何日志/Trace/异常中泄露 `VLM_API_KEY`。
3. `backend/app/agent/__init__.py` 导出：`FibaRuleRag`, `TraceStore`, `AgentRunner`, `run_agent_analysis`, `CALL_CATEGORY_LABELS`, `sample_frames`, `zoom_contact_region`, `get_whistle_acoustic_meta`, `search_fiba_rules`。

## 3. 测试与交付门槛
1. 新增 `tests/test_agent_runtime.py`（全部使用 `tmp_path` 与 `isolated_environment` 隔离）：
   - FIBA RAG 检索准确性（走步、掩护、违体、圆柱体、干扰球均能 Top-3 命中对应条款）；
   - 4 个原子工具正常路径与非法参数边界校验（如非法 `bbox`、非法 `fps`、缺失 `event_id` 降级）；
   - `mock` 模式下完整 Tool Calling 链路执行、不同策略参数（`sample_fps` / `max_tool_steps` / `rag_top_k`）行为差异验证；
   - `vlm` 模式下使用注入 `http_send` 模拟 OpenAI-Compatible Tool Call 回合，且验证 Trace/日志不泄露 `VLM_API_KEY`；
   - `TraceStore` 持久化落盘、倒序分页、筛选与 `get_trace` 查询测试。
2. 使用项目 `.venv` 执行全量后端测试：
   `.\.venv\Scripts\python.exe -m pytest -q`（零失败、零未预期跳过）。
3. 输出精简交付报告 `docs/features/agent-eval-harness/reports/AGT_WO_001_REPORT.md`，并在回复末尾附「✅ 本窗口任务已完成 · 下一步指引」交接卡片。
