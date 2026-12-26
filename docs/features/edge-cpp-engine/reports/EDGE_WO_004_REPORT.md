# EDGE-WO-004 交付报告

## 变更

分支 `feat/edge-cpp-engine`。以下路径相对 `edge/cpp/`，另新增本报告。

- 修改 `CMakeLists.txt`，增加 CLI、测试、ORT 探测与板端 RKNN 链接。003 的 WAV 头文件增加只读 NumSamples 查询，用于预留窗口统计和事件空间。
- `include/edge/frontend_gate.hpp`
- `src/dsp/frontend_gate.cpp`
- `include/edge/trigger_fsm.hpp`
- `src/app/trigger_fsm.cpp`
- `include/edge/inference_engine.hpp`
- `src/inference/mock_engine.cpp`
- `src/inference/onnx_engine.cpp`
- `src/inference/rknn_engine.cpp`
- `include/edge/perf_probe.hpp`
- `src/app/perf_probe.cpp`
- `tests/test_gate_and_fsm.cpp`
- `tests/test_engine_and_probe.cpp`
- `src/app/main.cpp`

## 构建、测试和回放

Windows x64，工具链沿用 EDGE-WO-003。GoogleTest v1.15.2 解压到临时目录。将 NuGet Microsoft.ML.OnnxRuntime 1.22.0 的 build/native/include 和 runtimes/win-x64/native 原目录解压至 $stage。CMake 探测到 onnxruntime.lib 和 DLL，编译 ONNX Runtime C API 后端。产物为 edge_audio_core、edge_tests、edge_audio_cli。

```powershell
$clionBin='C:\Program Files\JetBrains\CLion 2026.1\bin'
$env:Path="$clionBin\mingw\bin;$clionBin\cmake\win\x64\bin;$clionBin\ninja\win\x64;$env:Path"
$stage=Join-Path $env:TEMP edge02-host-1225
$build="$stage/host"
cmake -S edge/cpp -B $build -G Ninja -DBUILD_TARGET=HOST -DCMAKE_BUILD_TYPE=Release "-DEDGE_GTEST_DIR=$stage/googletest-1.15.2"
cmake --build $build -j 6
ctest --test-dir $build --output-on-failure
$ortBuild="$stage/ort-host"
cmake -S edge/cpp -B $ortBuild -G Ninja -DBUILD_TARGET=HOST -DCMAKE_BUILD_TYPE=Release "-DEDGE_GTEST_DIR=$stage/googletest-1.15.2" "-DEDGE_ONNXRUNTIME_ROOT=$stage"
cmake --build $ortBuild -j 6
ctest --test-dir $ortBuild --output-on-failure
& "$ortBuild/edge_tests.exe" --gtest_filter=Engine.OnnxGolden
$dataDir="data/edge_phase1_artifacts"
foreach ($caseName in @('tone_3200hz_noisy','silence','multi_burst_snr0')) {
  & "$ortBuild/edge_audio_cli.exe" --wav "$dataDir/golden/cases/$caseName/pcm.wav" --model "$dataDir/frame_mn10_mel.onnx" --backend onnx --gate both --perf-out "$stage/$caseName"
  if ($LASTEXITCODE -ne 0) { throw 'CLI failed' }
  Get-Content "$stage/$caseName/perf_report.md"
  Get-Content -Raw "$stage/$caseName/perf_report.json" | ConvertFrom-Json | select gate,inferences
}
```

最终 CTest 摘录如下。

```text
HOST Mock
100% tests passed, 0 tests failed out of 9
Total Test time (real) = 0.53 sec
HOST ONNX Runtime
100% tests passed, 0 tests failed out of 10
Total Test time (real) = 1.04 sec
```

覆盖低频抑制、哨音通过、20 帧拖尾与禁用统计，短段/超长过滤、滞回保持、先合并后过滤、峰值时钟，Mock 曲线触发、探针分位数与双格式导出、多线程回放及 003 回归。首轮修复了 Windows 文件句柄占用，使用渐弱正弦隔离滤波尾响并精确测试 20 帧拖尾。CLI 回归触发中文绝对路径转换异常，Windows 切换宽字符入口后通过。

### Golden 最大绝对误差

每例比对全部 250 个 logits。第一列以冻结 mel.f32 为输入，第二列以精确 pcm.f32 经 C++ Mel 计算，比较基准均为 logits.f32。阈值严格小于 1e-4。

| 用例 | Mel → ONNX | PCM → C++ Mel → ONNX |
|---|---:|---:|
| silence | 4.76837e-6 | 4.76837e-6 |
| tone_3200hz_noisy | 4.76837e-6 | 3.81470e-6 |
| multi_burst_snr0 | 3.33786e-6 | 4.76837e-6 |

### 门控对照

ONNX Runtime CPU，单会话单算子线程，CLI 读取 PCM16 WAV。每行 1 个 10 秒静态窗，先关再开。JSON 与 Markdown 以用例名分目录写入临时目录，双模式用 --gate both。每行仅一次观测，均值与 P50、P95、P99 相等，无法据此估算长尾或稳定加速比。

| 用例 | 门控 | 推理次数 | Mean / P50 / P95 / P99 (ms) | RTF | 跳过帧占比 | 工作集 KB |
|---|---|---:|---:|---:|---:|---:|
| tone_3200hz_noisy | 关 | 1 | 52.8763 | 0.00528763 | 0% | 65920 |
| tone_3200hz_noisy | 开 | 1 | 52.2584 | 0.00522584 | 0% | 67924 |
| silence | 关 | 1 | 52.6176 | 0.00526176 | 0% | 65660 |
| silence | 开 | 0 | 22.6778 | 0.00226778 | 100% | 65660 |
| multi_burst_snr0 | 关 | 1 | 53.5729 | 0.00535729 | 0% | 65852 |
| multi_burst_snr0 | 开 | 1 | 57.1215 | 0.00571215 | 0% | 67848 |

探针累加消费端各块的门控、Mel、模型调用和解码耗时，除以实际音频时长得到 RTF。文件打开、模型初始化、队列等待和报告写入在计时外。工作集在回放结束采样。高通信号用于能量判定，模型沿用冻结的原始 PCM 上下文。每 10 ms 检查门控，整窗休眠时省去模型调用，仍执行流式 Mel。两组含声 WAV 的推理次数相同。

## 边界与阻塞

- 固定模型每 10 秒执行一次，尾窗补零，事件仅覆盖有效音频。离线回放按采样时钟标记概率峰值。处理耗时与采集等待、实际触发延迟分别计量，当前只测得处理耗时。跨窗保留滞回状态，独立计算每窗反射边界。
- 实测覆盖 Windows HOST Mock 和 ORT FP32。RK3588 需要 Linux ALSA、rknn_api.h、librknnrt 和已转换模型。当前环境缺少目标 SDK 和板卡，板端构建、NPU 输出和 CPU/NPU 性能对比待验收。实时路径中引擎复用张量，第三方运行库内部堆行为待板端分析。
- 本窗口按冻结工单命名。HOST 验收无阻塞。

## ✅ 本窗口任务已完成 · 下一步指引

EDGE-00 复核 003、004 报告和 HOST 数据，安排 RK3588 编译及采集、推理、触发延迟验收。Phase 3 使用 TriggerEvent 的单调峰值时间戳。
