# EDGE-WO-009 声学前端增强消融与跨语言验收

`feat/edge-cpp-engine` · EDGE-06 · Windows HOST Release。专项 **8/8**、Python 全量 **23/23**、CTest **25/25**。两档 Golden 均通过。真实清单中唯一可评标注在六种混响加噪条件下均漏检，三档 Recall、F1 均为 0。

## 1. 变更范围

- `edge/python_eval/audio_frontend.py`、`rir_ablation.py`、`tests/test_audio_frontend_ablation.py` 实现 RIR、三档前端、Golden、消融与回归。
- `edge/cpp/include/edge/audio_frontend.hpp`、`src/dsp/audio_frontend.cpp`、`tests/test_audio_frontend_golden.cpp` 实现逐帧处理与对齐验证。`edge/cpp/CMakeLists.txt` 仅末尾追加，在构建目录生成 Golden。
- `docs/features/edge-cpp-engine/reports/EDGE_WO_009_REPORT.md` 为本报告。

## 2. 命令与实测

仓库根目录 PowerShell，项目 Python 3.14.3、NumPy 2.5.5、MinGW C++17、ONNX Runtime CPU。复用 Phase 2 本地依赖和 Phase 5 已导出的真实清单。报告输出位于临时目录下的 `smoke/`、`real/`，每组含 `ablation_report.json`、`ablation_report.md`。

```powershell
$cl='C:/Program Files/JetBrains/CLion 2026.1/bin'
$env:Path="$cl/mingw/bin;$cl/cmake/win/x64/bin;$cl/ninja/win/x64;$env:Path"
$stage="$env:LOCALAPPDATA/Temp/edge02-host-1225"
$b="$env:LOCALAPPDATA/Temp/edge06-wo009"
New-Item -ItemType Directory -Force $b
$env:TEMP=$b
$env:TMP=$b
$py='backend/.venv/Scripts/python.exe'
& $py -B -m pytest -q -p no:cacheprovider edge/python_eval/tests/test_audio_frontend_ablation.py
& $py -B -m pytest -q -p no:cacheprovider edge/python_eval/tests
& $py -B -m edge.python_eval.rir_ablation --synthetic-smoke --output-dir "$b/smoke"
& $py -B -m edge.python_eval.rir_ablation --manifest "$b/../edge05-real-bench/real_match_manifest.json" --output-dir "$b/real"
cmake -S edge/cpp -B "$b/build" -G Ninja -DBUILD_TARGET=HOST -DCMAKE_BUILD_TYPE=Release "-DEDGE_GTEST_DIR=$stage/googletest-1.15.2" "-DEDGE_ONNXRUNTIME_ROOT=$stage" "-DPython3_EXECUTABLE=$pwd/$py"
cmake --build "$b/build" -j 6
& "$b/build/edge_tests.exe" --gtest_filter=AudioFrontend.*
ctest --test-dir "$b/build" --output-on-failure
```

### 跨语言验收

每档逐帧比对 160,000 个小端 float32 样本。Golden 使用 seed 42、RT60 0.8 s、直混比 0 dB、SNR 5 dB。AGC 目标 RMS 0.1，最大增益 12，attack/release 为 20/200 ms。去混响采用历史功率平滑系数 0.9，谱增益下限 0.2。完整参数见构建目录 `frontend_golden/frontend_golden.json`。

| 档位 | 最大绝对误差 | 门槛 | 结果 |
|---|---:|---:|---|
| agc | 8.9407e-08 | < 1e-4 | 通过 |
| agc_dereverb | 8.9407e-08 | < 1e-4 | 通过 |

每档连续运行 10,000 帧（100 s），检查输出边界哨兵、有限值、限幅及稳态能量。工作区为定长数组，复用 FrontendGate 和 Fft512。MinGW `nm -Cu` 检查前端目标文件，未发现 new/malloc 引用。现有 FFT 仅公开功率谱，使用两次单位脉冲探测恢复相位，增强档每帧共 9 次功率变换。

### 消融实测

固定 frame_mn10_mel.onnx、seed 42、触发/释放阈值 0.50/0.25、事件容差 ±0.25 s。每格三档共用同一混音。复用已有混音逻辑，按哨声起点后 250 ms 计算信号 RMS，无标注轨采用全轨 RMS。逐轨独立匹配后汇总计数，FA/h 按总音频时长折算。

- 合成哨声 10 s，3 个标注，加白噪声。默认 18 行均为 TP 0、FP 0、FN 3，Recall、FA/h、F1 均为 0。
- 真实清单 3 条，2 条可读，共 109.268375 s，1 个正例。取另一条音轨远离标注的片段作背景。下表每格为 **Recall / FA/h / F1**，末列按三档顺序给出原始误报数。

| RT60 (s) | SNR (dB) | none | agc | agc_dereverb | 误报数 |
|---:|---:|---:|---:|---:|---:|
| 0.3 | 0 | 0 / 65.89 / 0 | 0 / 98.84 / 0 | 0 / 0 / 0 | 2 / 3 / 0 |
| 0.3 | 5 | 0 / 32.95 / 0 | 0 / 65.89 / 0 | 0 / 0 / 0 | 1 / 2 / 0 |
| 0.8 | 0 | 0 / 65.89 / 0 | 0 / 197.68 / 0 | 0 / 0 / 0 | 2 / 6 / 0 |
| 0.8 | 5 | 0 / 98.84 / 0 | 0 / 197.68 / 0 | 0 / 0 / 0 | 3 / 6 / 0 |
| 1.4 | 0 | 0 / 98.84 / 0 | 0 / 197.68 / 0 | 0 / 0 / 0 | 3 / 6 / 0 |
| 1.4 | 5 | 0 / 98.84 / 0 | 0 / 230.62 / 0 | 0 / 0 / 0 | 3 / 7 / 0 |

## 3. 契约与边界

处理粒度为 16 kHz 单声道每帧 160 点。Python 每次调用从零状态开始，末帧补零并截回同长。去混响以 512 点周期 Hann 窗和 OLA 重建，启动补零 352 点（22 ms），保留延迟并按原始时间轴计分。C++ 对齐 Python 默认参数。HOST 记录覆盖数值与长流稳定性，堆分配检查为代码及符号审查。

## 4. 遗留与交接

工程验收通过。清单中 1 条外链媒体缺失，另两条可读音轨仅有 1 个已标注正例。去混响档在当前网格内没有触发，零误报伴随漏检。交 EDGE-00 复核样本覆盖与阈值，现有结果不足以支持默认启用增强。
