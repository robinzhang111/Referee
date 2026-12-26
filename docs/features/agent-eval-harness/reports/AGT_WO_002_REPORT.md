# AGT-WO-002 交付报告

## 1. 文件

- 新增 `backend/app/eval_harness/` 下的 `__init__.py`、`dataset.py`、`metrics.py`、`badcase.py`、`evolve.py`、`store.py`。
- 新增 `backend/app/schemas/agent_eval.py`、`backend/app/api/agent_eval.py`、`tests/test_eval_harness_evolve.py` 和本报告。
- `backend/app/api/router.py` 增加模块导入与路由注册两行。

## 2. 实测结果

在 `feat/agent-eval-harness` 的 `backend/` 下使用项目虚拟环境。默认沙箱临时路径下首次全量运行有 29 项失败、41 项出错，涉及媒体文件写入与中文路径解码。复跑使用进程级 `PYTHONUTF8=1`、`PYTHONPATH` 指向仓库根目录，`TMP` 和 `TEMP` 指向本次独立短路径。测试数据已清理。

- `.\.venv\Scripts\python.exe -m pytest -q` 全量通过 562 项、167 个子测试，零失败、零跳过。
- `.\.venv\Scripts\python.exe -m pytest -q ../tests/test_eval_harness_evolve.py --tb=short` 最终专项 10 项通过，含全量采集后新增的关键样本多指标退化计数和 IoU 临界值验证。
- `.\.venv\Scripts\python.exe -m pytest -q tests ../tests/test_eval_harness_evolve.py --tb=short` 补跑 35 项通过，覆盖默认采集目录之外的 `backend/tests/`。上述命令均有 1 条 Starlette TestClient 的 httpx 弃用警告。
- 注入桩和 AGT-01 离线 mock 均完成六端点联调。9 条内置样本含 4 条关键样本。离线 mock 对比中平均 IoU 从 0.880 升至 0.961，关键退化为 0，判定 `PROMOTED`。注入测试覆盖均值提升但关键样本退化的 `REJECTED` 及 `BASELINE_ONLY`。

## 3. 契约与边界

以工作区冻结 SPEC 和 AGT-WO-002 为准。评测记录写入 `{data_dir}/eval_harness/runs.jsonl`。多类别判罚采用 micro-F1，Badcase 统计基线策略。准入默认容忍 0 条关键退化。

复盘表缺少独立判罚类别字段，导出时从复盘摘要、备注与片段标题匹配类别并沿用内置关键标记，未识别时归入 `other`。数据库少于 4 条时 `builtin_or_db` 使用内置集。联调使用离线 mock，真实 VLM 与人工校准集效果待验收。

## 4. 遗留阻塞项

无。

### ✅ 本窗口任务已完成 · 下一步指引

交接 AGT-00 在本分支验收评测台，核对 Badcase 跳转 Trace、A/B 指标差值和关键样本拦截明细。
