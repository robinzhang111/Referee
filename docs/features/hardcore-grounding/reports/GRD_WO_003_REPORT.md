# GRD-WO-003 交付报告

窗口 GRD-03 在 `feat/hardcore-grounding` 分支实施。新增契约测试 4/4 通过。旧测试的工作流断言阻塞全绿验收，详见第 4 节。

## 1. 改动与新增文件

- `edge/Dockerfile` 补齐 ca-certificates。检查 /usr/src/googletest/CMakeLists.txt 后显式设置 EDGE_GTEST_DIR，禁用 CMake 的 GTest 包查找，直接构建本地源码。依赖安装、模型与 Golden、C++ 编译、测试脚本依次分层。保留 pytest、CTest 和合成自检入口。
- `.github/workflows/ci-quality-gate.yml` 配置四分支 push 与全量 PR。后端 Python 3.12、前端 Node 22、端侧 HOST 三项并行，全部成功后由 quality-gate 生成报告并写入 GitHub Step Summary。
- `edge/scripts/tests/test_ci_and_docker_contract.py` 校验触发范围、四项任务及依赖、命令顺序、本地 GoogleTest 配置、系统包、COPY 源路径和容器入口。
- `docs/features/hardcore-grounding/reports/GRD_WO_003_REPORT.md` 为本报告。

## 2. 实际执行与结果

仓库根目录执行。使用项目 Python 3.14.3，关闭字节码与 pytest 缓存。EDGE_MULTIMODAL_CLI 指向此前在临时目录构建的 HOST 可执行文件。

| 检查 | 结果 |
|---|---|
| 新增契约测试 | 4 通过 |
| edge/scripts/tests | 27 通过，1 失败 |
| edge/python_eval/tests 与 edge/scripts/tests 合跑 | 52 通过，1 失败，同一旧断言 |
| 合成自检 | PASSED，四条规则通过，报告已生成 |
| Mel 骨干与 Golden | 均成功导出，最大 logits 误差 1.71661e-5 |
| 本地 HOST Release 构建与 CTest | 22/22 通过，构建日志显示从本地源码编译 gtest、gtest_main |
| git diff --check | 通过 |

```powershell
$cl='C:/Program Files/JetBrains/CLion 2026.1/bin'
$env:Path="$cl/mingw/bin;$cl/cmake/win/x64/bin;$cl/ninja/win/x64;$env:Path"
$stage="$env:USERPROFILE/AppData/Local/Temp/edge02-host-1225"
$b="$env:USERPROFILE/AppData/Local/Temp/grd02-fft"
$env:EDGE_MULTIMODAL_CLI="$b/build/edge_multimodal_cli.exe"
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONUTF8='1'
$env:OPENBLAS_NUM_THREADS='1'
backend/.venv/Scripts/python.exe -B -m pytest -q -p no:cacheprovider edge/scripts/tests/test_ci_and_docker_contract.py --tb=short
backend/.venv/Scripts/python.exe -B -m pytest -q -p no:cacheprovider edge/scripts/tests --tb=short
backend/.venv/Scripts/python.exe -B -m pytest -q -p no:cacheprovider edge/python_eval/tests edge/scripts/tests --tb=short
backend/.venv/Scripts/python.exe -B edge/scripts/quality_gate.py --self-check-synthetic --output-md "$b/gate_report.md"
backend/.venv/Scripts/python.exe -B -m edge.python_eval.export_mel_backbone --output-dir "$b/grd03/artifacts"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
backend/.venv/Scripts/python.exe -B -m edge.python_eval.generate_golden --mel-model "$b/grd03/artifacts/frame_mn10_mel.onnx" --output-dir "$b/grd03/artifacts/golden"
$env:EDGE_GOLDEN_DIR="$b/grd03/artifacts/golden"
cmake -S edge/cpp -B "$b/grd03/host" -G Ninja -DBUILD_TARGET=HOST -DCMAKE_BUILD_TYPE=Release "-DEDGE_GTEST_DIR=$stage/googletest-1.15.2" -DBUILD_TESTING=ON -DCMAKE_DISABLE_FIND_PACKAGE_GTest=ON -DFETCHCONTENT_FULLY_DISCONNECTED=ON "-DPython3_EXECUTABLE=$pwd/backend/.venv/Scripts/python.exe"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
cmake --build "$b/grd03/host" --parallel 4
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
ctest --test-dir "$b/grd03/host" --output-on-failure
git diff --check -- edge/Dockerfile .github/workflows/ci-quality-gate.yml
```

## 3. 验证边界

本机 Windows 使用既有 GoogleTest 1.15.2 源码目录替代 Ubuntu 的 /usr/src/googletest。此次未配置 C++ ONNX Runtime，CTest 覆盖 HOST 默认启用的 22 项。Docker CLI 可用，`docker info` 连接 dockerDesktopLinuxEngine 失败，镜像构建与启动待验。GitHub 托管执行器及前后端 Job 尚未实跑。GoogleTest 配置使用本地源码，系统包和 Python 依赖安装仍需要软件源。

## 4. 遗留阻塞项

`edge/scripts/tests/test_quality_gate.py::test_workflow` 第 106 行要求 push 和 PR 的分支集合恰好为 main 与 feat/edge-cpp-engine，后续断言还要求旧版三个 Job 及旧 needs。新工单要求四个推送分支、全量 PR 和四个 Job。两套契约互斥。

该文件与 quality_gate.py 均无改动，工作流和 Docker CMD 均保留完整测试。当前旧断言会使 edge-cpp-and-eval 失败，quality-gate 随之跳过，容器 CMD 也会在 pytest 阶段退出。请特性分支总控同步旧测试中的触发器、任务名、依赖及命令归属，再执行完整脚本套件与镜像验收。
