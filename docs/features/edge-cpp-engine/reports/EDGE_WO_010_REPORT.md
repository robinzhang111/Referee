# EDGE-WO-010 交付报告

## 1. 新增文件

- `edge/scripts/quality_gate.py` 实现四项准入规则，输出 JSON 与中文 Markdown。达标返回 0 / PASSED，拦截返回 1 / BLOCKED。
- `edge/scripts/tests/test_quality_gate.py` 覆盖边界、四类拦截、多工作点、量化对比、非法输入、合成自检和配置结构。
- `edge/Dockerfile` 安装评测依赖，构建 HOST，生成 Golden 样本并提供默认测试入口。
- `.github/workflows/ci-quality-gate.yml` 在推送和 PR 上执行三个 Job，门禁判定写入 GitHub 作业摘要。
- `docs/features/edge-cpp-engine/reports/EDGE_WO_010_REPORT.md`。

## 2. 本机执行与结果

分支 `feat/edge-cpp-engine`。Windows，`backend/.venv/Scripts/python.exe` 3.14.3。构建、Golden 样本和门禁报告均在用户临时目录。PowerShell 中 `$b` 为临时工作目录，`$gtest` 为本机 GoogleTest 1.15.2 源目录。PATH 包含 CLion MinGW、CMake、Ninja 和 FFmpeg。

```powershell
$py = "$PWD/backend/.venv/Scripts/python.exe"
$env:EDGE_GOLDEN_DIR = "$b/artifacts/golden"
$env:EDGE_MULTIMODAL_CLI = "$b/build/edge_multimodal_cli.exe"
& $py -B -m edge.python_eval.export_mel_backbone --output-dir "$b/artifacts"
& $py -B -m edge.python_eval.generate_golden --mel-model "$b/artifacts/frame_mn10_mel.onnx" --output-dir "$env:EDGE_GOLDEN_DIR"
cmake -S edge/cpp -B "$b/build" -G Ninja -DBUILD_TARGET=HOST -DCMAKE_BUILD_TYPE=Release "-DEDGE_GTEST_DIR=$gtest" "-DPython3_EXECUTABLE=$py"
cmake --build "$b/build" --parallel 4
ctest --test-dir "$b/build" --output-on-failure
& "$b/build/edge_tests.exe" --gtest_filter=Mel.Golden
& $py -B -m pytest -q edge/python_eval/tests edge/scripts/tests -p no:cacheprovider --tb=short
& $py -B -m pytest -q edge/scripts/tests -p no:cacheprovider --tb=short
& $py -B edge/scripts/quality_gate.py --help
& $py -B edge/scripts/quality_gate.py --self-check-synthetic --output-md "$b/gate_report.md" --output-json "$b/gate_report.json"
```

- Python 联跑 **47 passed**，独立复跑脚本 **24 passed**。修复 Windows 默认编码下重定向中文 JSON 的解码问题后，关闭 Python UTF-8 模式复测通过。
- 旧 HOST 构建缺少 MinGW 运行库路径，已补齐 PATH 并独立构建。Release CTest **22/22 通过**。独立复测 Mel.Golden，离线与流式最大绝对误差均为 `2.38419e-7`。
- 合成自检 **PASSED / 0**。Recall 为 1，FA/h 为 0，模拟 INT8 召回下降为 0，Mel 参考误差约 `3.72e-8`。已核对 JSON、Markdown 和 CLI 帮助。

## 3. 契约与验证边界

- 工单未指定单点评测 JSON 结构。采用 `recall`、`fa_per_hour`，可附 `fp32_recall` 与 `int8_recall` 或 `int8_recall_drop`。Golden 取 `--golden-max-err` 或报告的 `golden_max_abs_err`。报告缺少 Golden 或量化对比时仅裁决已提供的可选项。
- 阈值扫描逐个检查 `results[工作点].best_f1`，量化报告采用参考模型与 INT8 召回率之差，真实比赛逐场逐 SNR 检查。阈值 JSON 支持局部覆盖，等于阈值时放行。
- 合成自检使用三段模拟事件、帧概率量化与冻结的单位脉冲 Mel 参考值。跨语言对齐由 HOST CTest 单独验证。真实 INT8 模型掉点需输入实测报告。

## 4. 遗留阻塞项

本机 Docker Desktop Linux 引擎管道不可用，`docker build --check` 访问 Buildx 锁文件受限。Dockerfile 指令、COPY 源、CMD 和工作流 YAML 结构测试通过。镜像构建、默认 CMD 和 GitHub Actions 线上运行待 Linux 环境验收。

```sh
docker build -f edge/Dockerfile -t edge-gate .
docker run --rm edge-gate
```
