# EDGE-WO-007 · 亚秒滑窗与真实 MP4 回放

分支 `feat/edge-cpp-engine`，HOST Release，ONNX Runtime CPU。**22/22 CTest 通过。** 默认阈值检出标注 21.08 s，实际触发延迟 858.835 ms。全片另一次检出耗时 1097.35 ms，默认配置的全片 P95 超过 1 秒。仅将 offset 改为 0.40 后，两次实时触发均小于 1 秒。

## 1. 交付文件

- `edge/cpp/include/edge/sliding_window_detector.hpp`、`edge/cpp/src/app/sliding_window_detector.cpp`。预分配环缓和模型输入输出，左侧静音补齐。以 160 样本处理门控和 Mel，50 帧步长交替消费 12、13 个输出，按累计 40 ms 格点去重。保留滞回与合并，静音休眠推进零概率，EOF 排空尾窗。事件向量由调用方预留容量。
- `edge/cpp/include/edge/media/mp4_replay_feeder.hpp`、`edge/cpp/src/media/mp4_replay_feeder.cpp`。ffprobe 获取编码、尺寸及帧率。FFmpeg 复制 Annex-B 视频并生成同源 framecrc 包索引，音轨转单声道 16 kHz PCM16 WAV。保留 PTS、DTS、关键帧标志与解码顺序，按同一时钟交替回放，退出时清理临时文件。
- `edge/cpp/src/media/realtime_engine_cli.cpp`。视频、音频入环，按触发峰值等待后滚，对齐后异步写出 MP4、同名 JSON 与整场 `summary.json`。EOF 截短后滚。CLI 返回值 0 表示全部已检测事件落盘，1 表示有缺片，2 表示调用失败。
- `edge/cpp/tests/test_sliding_and_realtime.cpp`、`edge/cpp/CMakeLists.txt` 末尾。接入既有测试目标，新增 `edge_realtime_cli`。本机同时具备录像、模型、ORT 和 ffmpeg 时注册比赛回归。
- `docs/features/edge-cpp-engine/reports/EDGE_WO_007_REPORT.md`。

## 2. 构建、回归与实跑

在仓库根目录用 PowerShell 执行。临时根目录取 Windows 用户级 TEMP，复用 Phase 2 GoogleTest 与 ORT。原始录像只读。所有构建、解复用中间文件、日志及事件输出均在临时目录。

```powershell
$cl='C:/Program Files/JetBrains/CLion 2026.1/bin'
$env:Path="$cl/mingw/bin;$cl/cmake/win/x64/bin;$cl/ninja/win/x64;$env:Path"
$stage='C:/Users/ruxua/AppData/Local/Temp/edge02-host-1225'
$env:TEMP=[Environment]::GetEnvironmentVariable("TEMP","User")
$env:TMP=$env:TEMP
$b="$env:TEMP/edge04-wo007"
$v='比赛数据\2026-12-18_WCBA_山西VS山东_01\原始素材\2026-12-18_WCBA_山西VS山东_视频1.mp4'
$m='data/edge_phase1_artifacts/frame_mn10_mel.onnx'
cmake -S edge/cpp -B "$b/build" -G Ninja -DBUILD_TARGET=HOST -DCMAKE_BUILD_TYPE=Release "-DEDGE_GTEST_DIR=$stage/googletest-1.15.2" "-DEDGE_ONNXRUNTIME_ROOT=$stage"
cmake --build "$b/build" -j 6
ctest --test-dir "$b/build" --output-on-failure
& "$b/build/edge_realtime_cli.exe" --mp4 $v --model $m --out-dir "$b/final-fast"
& "$b/build/edge_realtime_cli.exe" --mp4 $v --model $m --out-dir "$b/final-live" --realtime
& "$b/build/edge_realtime_cli.exe" --mp4 $v --model $m --out-dir "$b/final-offset40" --realtime --offset 0.40
```

CLion 2026.1 的 CMake、Ninja、MinGW GCC 13.1.0，Release 构建成功。CTest 末段输出如下。完整日志在 `$b/build/Testing/Temporary/LastTest.log`。

```text
22/22 Test #22: Sliding.MatchReplay .......................   Passed    0.97 sec
100% tests passed, 0 tests failed out of 22
Total Test time (real) = 23.73 sec
```

Phase 2/3 共 17 项通过。Phase 4 覆盖静音、步长上下界、两种后端 Golden、非整输出格点及尾段冲刷、真实比赛回放。静音两后端均跳过 100%，推理 0 次。合成音用例的限制见第 3 节。

### 比赛结果

输入 `比赛数据\2026-12-18_WCBA_山西VS山东_01\原始素材\2026-12-18_WCBA_山西VS山东_视频1.mp4`，时长 35.033333 s。固定 ONNX、hop 0.5 s、门控开、onset 0.50、前后各 5 s。三次均检出 2 次，落盘 2 组，丢弃和失败均为 0。

| 模式 | offset | 14.96 s 触发延迟 ms | 21.16 s 触发延迟 ms | 均值 / P95 ms | Remux P95 ms | RTF | 推理次数 | 跳过率 | 峰值 KB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 全速，媒体时钟 | 0.25 | 1050 | 850 | 950 / 1050 | 80.803 | 0.019536 | 18 | 74.65% | 75672 |
| 实时，单调时钟 | 0.25 | 1097.35 | 858.835 | 978.094 / 1097.35 | 85.7626 | 1.00004 | 18 | 74.65% | 72652 |
| 实时对照，单调时钟 | 0.40 | 579.702 | 861.725 | 720.713 / 861.725 | 84.2642 | 1.00017 | 17 | 76.06% | 72932 |

延迟从 FSM 概率峰值的单调时间戳算到发出事件，包含状态机闭合等待。全速回放使用媒体进度估算，仅实时两行可判断墙钟延迟。RTF 为喂流开始至录制队列排空耗时除以媒体时长，模型初始化和预解复用在计时外。P95 按向上取整的最近秩计算，2 个事件时等于最大值。Windows RSS 使用 CLI 进程峰值工作集。

标注 21.08 s 对应事件起点 21.08 s、峰值 21.16 s、结束 21.40 s、峰值概率 0.635949。另一候选为 14.96–15.52 s，峰值 14.96 s、概率 0.519552，人工标签待确认。offset 0.40 时两次结束点分别为 15.08、21.36 s。

### 零重编码校验

```powershell
ffprobe -v error -show_entries stream=codec_name,width,height,avg_frame_rate,duration -of compact $v
$orig=@(ffprobe -v error -select_streams v:0 -show_packets -show_entries packet=data_hash -show_data_hash sha256 -of csv=p=0 $v)
Get-ChildItem "$b/final-live/*.mp4" | ForEach-Object {
 $item=$_.FullName
 $pack=@(ffprobe -v error -select_streams v:0 -show_packets -show_entries packet=data_hash -show_data_hash sha256 -of csv=p=0 $item)
 $i=[array]::IndexOf($orig,$pack[0])
 $bad=@(0..($pack.Count-1) | Where-Object {$pack[$_] -ne $orig[$i+$_]})
 "start=$i n=$($pack.Count) mismatches=$($bad.Count)"
 ffprobe -v error -show_entries stream=codec_name,width,height,start_time,duration,nb_frames -of compact $item
 ffmpeg -v error -xerror -i $item -f null -
 "exit=$LASTEXITCODE"
}
```

原片与两段实时切片均为 HEVC 1040×720、AAC，视频 30 fps。FFmpeg 对两个片段分别完整解码，退出码均为 0。按 ffprobe 逐视频包 SHA-256 与源文件连续包序列比对，首段从原始包 261 起 335 包、次段从包 437 起 348 包，合计 **683/683 一致**。默认实时输出位于 `$b/final-live`。

| 触发峰值 | 请求区间 s | 关键帧对齐后起点 s | MP4 时长 s | 环缓首包音视频偏差 ms | Remux ms |
|---:|---|---:|---:|---:|---:|
| 14.96 | 9.96–19.96 | 8.80 | 11.167710 | 0 | 72.327 |
| 21.16 | 16.16–26.16 | 14.666667 | 11.500771 | 3.333 | 85.7626 |

另用 ffmpeg 在临时目录生成 6 秒 H.264/AAC、25 fps 样片，Mock 后端配合显式 `--ffmpeg-path`、前后各 1 秒，检出峰值 2.24 s，落盘 1/1，56 个视频包全部与原片一致，解码退出码 0。

## 3. 契约差异与验证边界

- 指定录像在本机为 HEVC。保留 H.264 的 `h264_mp4toannexb` 路径，HEVC 用 `hevc_mp4toannexb`。冻结包枚举只有 `kVideoH264` 能进入视频环，回放器用该槽传递压缩视频，实际编码由 `Codec()` 与汇总记录。Phase 3 原 CLI 固定 H.264。回放专用封装器用对齐快照的关键帧、包数和终点回读原 MP4 样本表，保留 B 帧时间戳，音视频均 `-c copy`。因此异步封装结束前原文件须可读。快照的音频包数和偏差指 PCM 环，输出音轨复制原 AAC。关键帧前滚使片段长于 10 秒。
- 实际 Golden `tone_3200hz_noisy/pcm.wav` 是连续 10 秒纯音加噪声，超过 FSM 最大有效时长 3 秒，冻结 `logits.f32` 最大值为 −8.452。原样 20 次滑窗，Mock、ONNX 默认均输出 0 个有效事件。保留该负例，另将 4.25–4.50 s 之外的样本置零模拟短哨。Mock 默认阈值、ONNX 仅测试中用 0.004/0.002，分别单次触发，实际延迟 614.76、605.679 ms。此项验证滑窗时序与去重，原样 Golden 默认正检门槛仍未满足。真实录像使用工单默认阈值独立验证。
- 实现复用现有 `IInferenceEngine`、`StreamingMelExtractor`、`HysteresisTriggerFsm`、`GopRingBuffer`、`MonotonicEventAligner`、`AsyncEventRecorder`。单声道 WAV 和视频在回放前导出，实时节拍从首包起算。测试范围为 Windows HOST CPU。未进行板端或现场采集验收。

## 4. 遗留与交接

默认配置的标注事件达标，全片 P95 超过 1000 ms。0.40 对照仅代表该片段，默认配置保留 0.25。固定 FSM 需等待事件结束与合并间隔，较长事件无法保证从峰值起一秒内闭合。

### ✅ 本窗口任务已完成 · 下一步指引

EDGE-04 已交付 WO-007 实现、回归与实测。交 EDGE-00 复核原始 Golden 正例定义、默认阈值下全片延迟及 HEVC 回放封装方式。验收状态为待复核。EDGE-05 可独立使用标注和原片做阈值评测。
