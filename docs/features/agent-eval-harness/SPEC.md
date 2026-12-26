# 多模态判罚复盘 Agent 与 Harness 自进化评测平台规格书（SPEC）

- **所属分支**：`feat/agent-eval-harness`（基于 `main` `v2.0.0` 独立开发，验收后合入 `main`）
- **特性总控窗口**：`[Gemini] AGT-00 | 多模态Agent与Harness自进化总控`（全栈模式：Gemini 管架构、契约冻结、前端可观测看板与验收；Codex 管后端 Agent/RAG/Harness 实现与单测）
- **核心定位**：打造面向视频/多模态场景的「Agent 从 0 到 1 编排 + FIBA 规则 RAG + 全链路 Trace 可观测 + Badcase 自动挖掘归因 + Harness 自进化 A/B 准入闭环」平台能力（与自动驾驶 Corner Case 挖掘与评测自进化平台 100% 方法论同构）。

---

## 1. 总体闭环架构

```text
[视频片段 + 哨声事件] ──▶ [多模态判罚复盘 Agent (Tool Calling + FIBA RAG)] ──▶ [JSONL 全链路 Trace 可观测]
                                              │                                         │
                                              ▼                                         ▼
[策略配置库 (Prompt/抽帧)] ◀── 准入晋级/拦截 ── [Harness 自进化 A/B 回归引擎] ◀── [Badcase 自动挖掘与聚类归因]
```

---

## 2. 三大核心模块

### 模块 1：多模态判罚复盘 Agent + FIBA 规则 RAG + Trace（`backend/app/agent/`，归属 `AGT-01`）
1. **本地轻量 FIBA 规则 RAG 知识库**：
   - 内置结构化 FIBA 篮球判罚规则条目（犯规/违例定义、圆柱体原则、掩护、违体、走步、干扰球等，含条款号与判罚要点）；
   - 实现离线零重型依赖的混合检索（中文分词/字符 n-gram + BM25/TF-IDF，可选外接 Embedding），返回 Top-K 相关规则条款与得分。
2. **4 个标准原子工具（Tool Calling 编排）**：
   - `sample_frames(media_id, start_sec, end_sec, fps)`：粗采样关键帧序列；
   - `zoom_contact_region(media_id, time_sec, bbox)`：局部高清裁剪放大查看犯规接触/记录台手势；
   - `get_whistle_acoustic_meta(event_id)`：读取哨声时间戳、置信度、连哨合并证据等声学元数据；
   - `search_fiba_rules(query, top_k)`：检索对应 FIBA 规则条款。
3. **双后端可测 Agent 执行器**：
   - 支持 **确定性离线 Mock/Rule VLM 后端**（无需外网和 API Key 即可 100% 跑通全链路单测与评测）以及 **OpenAI-Compatible 真实 VLM 后端**（读取 `VLM_API_KEY` / `VLM_BASE_URL` / `VLM_MODEL`）；
   - 输出严格结构化结果：建议起止边界、初步犯规/违例归因、引用 FIBA 条款列表、中文判罚依据与置信度。
4. **全链路结构化 Trace 可观测日志**：
   - 每次 Agent 运行落盘结构化 JSONL Trace（`trace_id`、`steps[]` 含工具名、入参/出参摘要、耗时 ms、估算 Token、重试与错误码），并提供查询 API。

### 模块 2：评测 Harness + Badcase 自动归因 + 策略自进化（`backend/app/eval_harness/`，归属 `AGT-02`）
1. **离线基准集与自动化评测引擎**：
   - 支持从本地 SQLite 人工校准片段导出/加载离线评测基准集（Ground Truth 起止时间 + 判罚标签 + 规则要点）；
   - 统一计算核心指标：起点/终点误差 `MAE_start` / `MAE_end`、时间区间 `IoU`、判罚标签命中率 `call_f1`、规则引用合法率 `rule_grounding_rate`、平均延迟与 Token 成本。
2. **Badcase 自动挖掘与失败模式归因器**：
   - 自动筛选低分/失败样本，按规则与 Trace 轨迹聚类归因（如 `boundary_drift_start`、`boundary_drift_end`、`tool_timeout_or_error`、`rule_hallucination`、`low_confidence_fallback`），产出结构化 Badcase 报告与高频失败模式排行。
3. **Harness 自进化 A/B 对比与防退化准入引擎**：
   - 支持版本化策略配置（Prompt 模板、采样帧率、工具最大步数、RAG Top-K）；
   - 一键对比 Baseline 与 Candidate 策略跑同一基准集，输出 A/B 指标差值报告；
   - **防退化准入门禁（Promotion Gate）**：仅当全量核心指标净提升且关键回归子集零退化时判定 `PROMOTED`，否则判定 `REJECTED` 并列出退化样本明细。
4. **REST API 暴露（`backend/app/api/agent_eval.py`）**：
   - `POST /api/agent/analyze-clip`（触发单条片段多模态 Agent 分析并返回带 `trace_id` 的结果）；
   - `GET /api/agent/traces`、`GET /api/agent/traces/{trace_id}`（查询 Trace 列表与完整调用链详情）；
   - `POST /api/eval-harness/run`、`GET /api/eval-harness/runs`、`GET /api/eval-harness/runs/{run_id}`（执行/查询评测与自进化 A/B 对比报告）。

### 模块 3：前端可观测与自进化看板（`frontend/`，归属 `AGT-00`）
- 新增独立页面 `/agent-eval`（接入左侧边栏）并在复盘抽屉提供「运行多模态 Agent 辅助研判」入口：
  - **Agent Trace 链路透视**：可视化展示每一步 Tool Calling 时间轴、耗时、命中的 FIBA 规则条款与 Token 消耗；
  - **Badcase 聚类分布卡片**：直观展示各失败模式占比与一键查看对应 Badcase；
  - **Harness 自进化 A/B 对比面板**：展示 Baseline vs Candidate 指标变化、准入状态徽章（`已晋级 PROMOTED` / `已拦截 REJECTED`）与退化明细。
