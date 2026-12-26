# GRD-WO-003：Docker 构建加固与 GitHub Actions 全栈四合一质量门禁

- **所属分支**：`feat/hardcore-grounding`
- **承接窗口**：Codex `GRD-03`
- **独占写边界**：
  - `edge/Dockerfile`
  - `.github/workflows/ci-quality-gate.yml`
  - `edge/scripts/tests/test_ci_and_docker_contract.py`（新增）
  - `docs/features/hardcore-grounding/reports/GRD_WO_003_REPORT.md`（交付报告）
  - **严禁触碰**：`backend/`、`frontend/`、`edge/cpp/`、`edge/python_eval/`、`edge/scripts/quality_gate.py`、`edge/scripts/tests/test_quality_gate.py`。

---

## 1. 背景与目标
排查发现现有 `edge/Dockerfile` 与 `.github/workflows/ci-quality-gate.yml` 存在两处云端隐患：
1. `edge/Dockerfile` 基于 `python:3.11-slim` 使用 `--no-install-recommends` 但未安装 `ca-certificates`（以及 `git`/`unzip`），而 Debian/Ubuntu 的 `libgtest-dev` 仅安装源码不提供预编译 `GTestConfig.cmake`，导致 CMake 回退 `FetchContent` 下载 GoogleTest ZIP 时在容器内触发 HTTPS 证书校验失败；若直接利用 `/usr/src/googletest` 传 `-DEDGE_GTEST_DIR=/usr/src/googletest` 则连外网下载都不需要，构建既快又 100% 离线稳健！
2. 当前 GitHub Actions 仅跑了 `edge/` 子目录，未将主线 `backend`（FastAPI/SQLite/Agent/Harness 测试）与 `frontend`（TypeScript + Vitest + Vite Build）纳入 CI 门禁。

---

## 2. 冻结契约与实现要求

### 2.1 加固 `edge/Dockerfile`
1. `apt-get install -y --no-install-recommends` 补齐 `ca-certificates`（同时保留 `build-essential cmake ffmpeg libgtest-dev`）；
2. CMake 配置显式检测/传入 `-DEDGE_GTEST_DIR=/usr/src/googletest`（Ubuntu/Debian `libgtest-dev` 标准源码路径），彻底消除容器构建期间向 GitHub 重复拉取 GoogleTest ZIP 的网络抖动与 TLS 风险；
3. 确保 `COPY` 顺序合理、层缓存友好，`CMD` 保持一键跑通 `pytest` + `ctest` + `quality_gate.py --self-check-synthetic`。

### 2.2 升级 `.github/workflows/ci-quality-gate.yml` 为全栈四合一流水线
- 触发分支：`push`（`main`, `feat/edge-cpp-engine`, `feat/hardcore-grounding`, `feat/agent-eval-harness`）与所有 `pull_request`。
- 包含 **4 个清晰 Job**（全部 `ubuntu-latest`）：
  1. **`backend-pytest`**：
     - 安装 `ffmpeg`、设置 Python `3.12`（或 `3.11`），安装 `backend`（`pip install -e "backend[dev]"` + `onnxruntime numpy`）；
     - 执行 `pip check` 与全量后端测试（在 `backend/` 下运行 `PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider ../tests tests`）。
  2. **`frontend-build-and-test`**：
     - 设置 Node.js `22`（带 npm cache），在 `frontend/` 执行 `npm ci`（若无 lockfile 则 `npm install`）、`npx tsc --noEmit`、`npm run test`、`npm run build`。
  3. **`edge-cpp-and-eval`**：
     - 安装 `ffmpeg libgtest-dev` 与 Python 评测依赖；
     - 先导出纯 Mel 骨干与 Golden（`export_mel_backbone` + `generate_golden`），再用 `-DEDGE_GTEST_DIR=/usr/src/googletest` 构建 `edge/cpp`（`BUILD_TARGET=HOST`, `BUILD_TESTING=ON`），运行 `ctest --test-dir /tmp/host --output-on-failure` 以及 `pytest -q edge/python_eval/tests edge/scripts/tests`。
  4. **`quality-gate`**：
     - `needs: [backend-pytest, frontend-build-and-test, edge-cpp-and-eval]`；
     - 运行 `python -B edge/scripts/quality_gate.py --self-check-synthetic --output-md gate_report.md` 并输出到 `$GITHUB_STEP_SUMMARY`。

---

## 3. 测试与验收标准
1. 新增 `edge/scripts/tests/test_ci_and_docker_contract.py`：
   - 解析 `.github/workflows/ci-quality-gate.yml` YAML，断言 4 个 Job（`backend-pytest`、`frontend-build-and-test`、`edge-cpp-and-eval`、`quality-gate`）完整存在、`quality-gate.needs` 包含前三个 Job、所有 CMake 测试构建均传入 `EDGE_GTEST_DIR`；
   - 解析 `edge/Dockerfile`，断言包含 `ca-certificates`、`EDGE_GTEST_DIR=/usr/src/googletest` 以及所有被 `COPY` 的源路径在仓库中真实存在。
2. 在本机运行 `pytest -q edge/scripts/tests` 全绿（既有 `test_quality_gate.py` 24 项 + 新增契约测试全部通过）；
3. 输出精简交付报告 `docs/features/hardcore-grounding/reports/GRD_WO_003_REPORT.md` 与交接卡片。
