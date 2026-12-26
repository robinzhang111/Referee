# AGT-WO-001 交付报告

## 1. 新增文件

- `backend/app/agent/{__init__,fiba_rag,tools,trace,runner}.py` 实现 22 条中文规则、离线检索、四个工具、双后端与线程安全 JSONL Trace。
- `tests/test_agent_runtime.py` 新增 27 项隔离测试。
- `docs/features/agent-eval-harness/reports/AGT_WO_001_REPORT.md` 为本报告。

## 2. 实测结果

分支为 `feat/agent-eval-harness`。在 `backend/` 使用项目 Python 3.14.3，测试数据由 `isolated_environment` 与 `tmp_path` 隔离。沙箱长临时路径下媒体上传失败，系统临时目录下另有 3 项子进程中文编码失败。改用系统临时目录并为测试进程开启 UTF-8 后全量通过。

```powershell
$env:PYTHONUTF8 = '1'
.\.venv\Scripts\python.exe -m pytest -q
```

562 passed，167 subtests passed，0 failed，0 skipped，耗时 277.11 秒。唯一警告为 Starlette TestClient 的 httpx 弃用提示。另用临时目录 TestClient 联调研判、Trace 列表与详情、内置 8 样本双策略评测，返回 200，共查到 17 条 Trace。

## 3. 契约与验证边界

采用冻结 SPEC §3–4 的 `FibaRuleRag`、`TraceStore`、`AgentRunner`、`run_agent_analysis` 与 `agent_traces/traces.jsonl`。规则为 [FIBA 2024 官方规则](https://assets.fiba.basketball/image/upload/documents-corporate-fiba-official-rules-2024-v10a.pdf) 的中文摘要。采样与放大返回模拟元数据，声学工具支持真实数据库。Mock 边界和成本为模拟值。VLM 使用注入传输验证工具回合、引用过滤、异常回退和密钥脱敏，真实服务待联调。

## 4. 遗留阻塞项

无。

### ✅ 本窗口任务已完成 · 下一步指引

AGT-00 可在特性分支验收复盘抽屉、Trace 看板和 A/B 结果。真实 VLM 联调需配置服务地址、模型与密钥。
