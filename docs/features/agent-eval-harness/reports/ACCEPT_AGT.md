# 多模态判罚复盘 Agent 与 Harness 自进化评测平台整体验收报告（ACCEPT_AGT）

- **所属分支**：`feat/agent-eval-harness`
- **验收窗口**：`[Gemini] AGT-00 | 多模态Agent与Harness自进化总控`
- **验收结论**：**✅ 全部工单通过验收（可合入 `main`）**

---

## 1. 工单与独占写边界核查

| 工单 | 窗口 | 交付范围 | 边界核查 | 验收状态 |
|---|---|---|---|---|
| `AGT-WO-001` | Codex `AGT-01` | `backend/app/agent/{__init__,fiba_rag,tools,trace,runner}.py`、`tests/test_agent_runtime.py` | 零越界、零冲突 | ✅ 已验收 |
| `AGT-WO-002` | Codex `AGT-02` | `backend/app/eval_harness/{__init__,dataset,metrics,badcase,evolve,store}.py`、`backend/app/schemas/agent_eval.py`、`backend/app/api/agent_eval.py`、`backend/app/api/router.py`（仅新增注册）、`tests/test_eval_harness_evolve.py` | 零越界、零冲突 | ✅ 已验收 |
| `AGT-WO-003` | Gemini `AGT-00` | `frontend/src/pages/AgentEvalPage.tsx`、`frontend/src/api/mockAgentEval.ts`、`frontend/src/components/ReviewDrawer.tsx`、`frontend/src/components/Layout.tsx`、`frontend/src/App.tsx`、`frontend/src/types/api.ts`、`frontend/src/api/{index,mockData}.ts`、`frontend/src/styles.css`、`frontend/src/__tests__/agentEval.test.tsx` | 零越界、零冲突 | ✅ 已验收 |

---

## 2. 自动化验证与联调结果

1. **后端新增专项测试**（`.\.venv\Scripts\python.exe -m pytest -q ../tests/test_agent_runtime.py ../tests/test_eval_harness_evolve.py`）：
   - **37 passed, 0 failed, 0 skipped**（耗时 6.83s）。
2. **后端全量回归**（见 `AGT_WO_001_REPORT.md` 与 `AGT_WO_002_REPORT.md`，`PYTHONUTF8=1`）：
   - **562 passed, 167 subtests passed, 0 failed, 0 skipped**。
3. **前后端真实 API 契约联调（FastAPI `TestClient` 端到端冒烟）**：
   - 使用前端 `AgentEvalPage.tsx` 实际请求载荷依次调用 6 个端点：
     - `POST /api/agent/analyze-clip` → `200 OK`（命中 `illegal_screen`，4 步 Tool Calling + FIBA 条款引用 + JSONL Trace 落盘）；
     - `GET /api/agent/traces` & `GET /api/agent/traces/{trace_id}` → `200 OK`；
     - `POST /api/eval-harness/run`（Baseline `1.0fps` vs Candidate `2.0fps + RAG Top-4`）→ `200 OK`，准入门禁判定 `PROMOTED`；
     - `POST /api/eval-harness/run`（退化策略 `max_tool_steps=2, rag_top_k=0`）→ `200 OK`，准入门禁拦截 `REJECTED`（`regressions=4`）；
     - `GET /api/eval-harness/runs` & `GET /api/eval-harness/runs/{run_id}` → `200 OK`。
4. **前端类型检查、全量单测与生产构建**：
   - `npx tsc --noEmit`：0 错误；
   - `npx vitest run`：**10 个测试文件 / 64 条用例全部通过**；
   - `npm run build`：生产构建通过。

---

## 3. 已知边界与后续建议

- 离线 `mock` 后端与可注入 `http_send` VLM 传输已全量验证，密钥严格脱敏；若需启用真实线上 VLM 服务，配置环境变量 `VLM_API_KEY`、`VLM_BASE_URL`、`VLM_MODEL` 并在请求中传入 `backend_mode="vlm"` 即可。
- 当前工作区所有变更位于 `feat/agent-eval-harness` 分支，尚未提交与合入 `main`；建议确认无误后在特性分支提交并按 `docs/FEATURE_BRANCH_GUIDE.md` 第 4 节合入 `main`。
