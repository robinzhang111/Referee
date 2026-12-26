# EDGE-WO-003 交付报告

## 变更

在 `edge/cpp/` 新增以下文件及本报告。

- `CMakeLists.txt`，C++17 静态库 edge_audio_core，HOST 默认，RK3588 启用 ALSA。
- `include/edge/{audio_source,spsc_ring_buffer,streaming_mel}.hpp`。
- `src/audio/{wav_audio_source,alsa_audio_source}.cpp`，`src/dsp/fft512.hpp`，`src/dsp/{fft512,streaming_mel}.cpp`。
- `tests/{test_spsc_and_audio,test_streaming_mel_golden}.cpp`。

## 构建和验收

Windows x64，CLion 2026.1 自带 CMake 4.2.2、Ninja、MinGW GCC 13.1.0。PATH 原有 g++ 启动时报系统 DLL 重定位错误。GoogleTest v1.15.2 在临时目录解压，构建、报告样本均在仓库外。仓库根目录 PowerShell 执行：

```powershell
$clionBin='C:\Program Files\JetBrains\CLion 2026.1\bin'
$env:Path="$clionBin\mingw\bin;$clionBin\cmake\win\x64\bin;$clionBin\ninja\win\x64;$env:Path"
$stage=Join-Path $env:TEMP edge02-host-1225
$build="$stage/host"
cmake -S edge/cpp -B $build -G Ninja -DBUILD_TARGET=HOST -DCMAKE_BUILD_TYPE=Release "-DEDGE_GTEST_DIR=$stage/googletest-1.15.2"
cmake --build $build -j 6
ctest --test-dir $build --output-on-failure
& "$build/edge_tests.exe"
```

首次 4/5，Windows 中文路径的 WAV 打开失败，改用 filesystem::u8path 后复测输出如下。

```text
100% tests passed, 0 tests failed out of 5
Total Test time (real) = 0.33 sec
hann 0 bank 0
PCM error 1.52588e-05
```

空满回绕、100 万双线程有序传输、160000 采样与时间戳递增均通过。表内为最大绝对误差，使用 pcm.f32。离线与流式全帧均直接对照 mel.f32，流式以 160 和 512 两种块长验证，末尾 Flush 补齐 1000 帧。

| 用例 | 离线 | 流式 160 | 流式 512 | 流式与离线第 2–997 帧 |
|---|---:|---:|---:|---:|
| silence | 0 | 0 | 0 | 0 |
| tone_3200hz_noisy | 2.38419e-7 | 2.38419e-7 | 2.38419e-7 | 0 |
| multi_burst_snr0 | 2.38419e-7 | 2.38419e-7 | 2.38419e-7 | 0 |

## 边界与阻塞

按工单文件清单命名。WAV 在 Open 预读，Read 以首样本时钟加采样偏移打标。连续流输出按时间优先，调用者为当前块预留足够帧数。HOST 无阻塞。ALSA 采集和 ARM64 构建待板端验证。

## ✅ 本窗口任务已完成 · 下一步指引

EDGE-02 继续 EDGE-WO-004，使用本次静态库、冻结模型和同一 Golden 包。
