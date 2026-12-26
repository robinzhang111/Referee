# EDGE-WO-010：Docker 容器化与 GitHub Actions 自动化评测拦截门禁（Quality Gate）

- **所属分支**：`feat/edge-cpp-engine`
- **承接窗口**：Codex `EDGE-07`
- **独占写边界**：
  - `edge/Dockerfile`（新增）
  - `edge/scripts/quality_gate.py`（新增）
  - `edge/scripts/tests/test_quality_gate.py`（新增）
  - `.github/workflows/ci-quality-gate.yml`（新增）
  - `docs/features/edge-cpp-engine/reports/EDGE_WO_010_REPORT.md`（交付报告）
  - **严禁触碰**：`backend/`、`frontend/`、`edge/cpp/`、`edge/python_eval/` 既有源码文件。

---

## 1. 业务与求职目标
补齐工业级 AI 平台 / 智驾 CICD 测试拦截工程底座：确保每次代码提交或模型更新都经过自动化容器化测试与精度/误差准入门禁，防止掉点或跨语言对齐漂移混入主线。

---

## 2. 冻结契约与实现要求

### 2.1 自动化评测准入拦截脚本（`edge/scripts/quality_gate.py`）
提供 CLI（支持 `--help`）：
```powershell
python -B edge/scripts/quality_gate.py \
  --thresholds-json <optional_json> \
  --eval-json <eval_report.json> \
  [--golden-max-err <float>] \
  [--output-md <gate_report.md>] \
  [--output-json <gate_report.json>]
```
- **核心门禁规则**（默认阈值可由 `--thresholds-json` 覆盖）：
  1. `min_recall`（默认 `0.75`）：评测报告中关键工作点或目标 SNR 下的 Recall 低于阈值则拦截；
  2. `max_fa_per_hour`（默认 `15.0`）：FA/h 高于阈值则拦截；
  3. `max_golden_abs_err`（默认 `1e-4`）：跨语言 Golden 数值最大绝对误差超过阈值则拦截；
  4. `max_int8_recall_drop`（默认 `0.05`）：若报告包含 FP32 vs INT8 对比且掉点超阈值则拦截。
- **行为与输出**：
  - 全部通过返回退出码 `0`（`status: "PASSED"`）；
  - 任一项不达标返回非 0（`1`，`status: "BLOCKED"`），并列出每条被拦截项的实测值、阈值和中文原因；
  - 支持 `--self-check-synthetic` 模式：在无外部数据集的 CI 环境中自动跑一遍轻量化合成评测 + Golden 检查并完成门禁裁决。

### 2.2 轻量 Docker 镜像（`edge/Dockerfile`）
- 基于 `python:3.11-slim`（或 `ubuntu:22.04`），安装 `build-essential`、`cmake`、`ffmpeg`、`libgtest-dev`（或允许 CMake 拉取）及最小 Python 评测依赖（`numpy`、`pytest`、`onnxruntime`）；
- 默认 `CMD` 可一键执行 Python 评测单测 + C++ `BUILD_TARGET=HOST` 构建与 `ctest` + `quality_gate.py --self-check-synthetic`。

### 2.3 GitHub Actions 质量门禁流水线（`.github/workflows/ci-quality-gate.yml`）
- 触发条件：`push` 与 `pull_request`（针对 `main` 与 `feat/edge-cpp-engine`）；
- 包含 3 个清晰 Job（均跑在 `ubuntu-latest`）：
  1. `python-eval-tests`：安装 `numpy`/`pytest`/`onnxruntime`，运行 `pytest -q edge/python_eval/tests edge/scripts/tests`；
  2. `cpp-host-build-and-gtest`：使用 CMake 构建 `edge/cpp`（`BUILD_TARGET=HOST`）并运行 `ctest --output-on-failure`；
  3. `quality-gate`：依赖前两项，运行 `python -B edge/scripts/quality_gate.py --self-check-synthetic --output-md gate_report.md` 并将门禁报告写入 `$GITHUB_STEP_SUMMARY`。

---

## 3. 测试与验收标准
1. 新增 `edge/scripts/tests/test_quality_gate.py`（全部 `tmp_path` 隔离）：
   - 验证全部达标时返回 `0` 与 `status == "PASSED"`；
   - 验证 Recall 掉点、FA/h 超标、Golden 误差 `> 1e-4`、INT8 掉点超标 4 种拦截场景均准确返回非 `0` 并输出明确拦截项；
   - 验证 `--self-check-synthetic` 端到端跑通；
   - 验证 `.github/workflows/ci-quality-gate.yml` 与 `edge/Dockerfile` 语法/关键指令结构合法。
2. 在本机执行 `pytest -q edge/scripts/tests` 与 `python -B edge/scripts/quality_gate.py --self-check-synthetic` 全绿；
3. 输出精简交付报告 `docs/features/edge-cpp-engine/reports/EDGE_WO_010_REPORT.md` 与交接卡片。
