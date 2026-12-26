# EDGE-WO-006 交付报告

分支 `feat/edge-cpp-engine`。005 已先验收。006 在 Windows HOST 完成多模态事件录制、回流与短时拷机。硬件验证见末尾交接。

## 1. 交付文件

- `edge/cpp/include/edge/media/event_recorder.hpp`、`edge/cpp/src/media/{event_recorder,remuxer_avformat,remuxer_ffmpeg_cli,multimodal_cli}.cpp`
- `edge/cpp/CMakeLists.txt` 尾部追加目标、探测和测试注册，`edge/cpp/tests/test_media_recorder_and_remux.cpp`
- `edge/scripts/{backflow_event.py,deploy_rk3588.sh,soak_test.py,tests/test_phase3_scripts.py}` 及本报告。

## 2. 实测与复现

使用 CLion 2026.1 MinGW、Ninja、CMake，复用 Phase 2 的 GoogleTest 与 ONNX Runtime。临时构建目录取自用户级 TEMP。FFmpeg/ffprobe 位于 PATH。Python 测试通过 EDGE_MULTIMODAL_CLI 定位仓库外的可执行文件。以仓库根目录为工作目录。

```powershell
$cl='C:/Program Files/JetBrains/CLion 2026.1/bin'
$env:Path="$cl/mingw/bin;$cl/cmake/win/x64/bin;$cl/ninja/win/x64;$env:Path"
$stage="$env:TEMP/edge02-host-1225"
$d="$env:TEMP/edge03-host-1225"
$build="$d/host"
cmake -S edge/cpp -B "$build" -G Ninja -DBUILD_TARGET=HOST -DCMAKE_BUILD_TYPE=Release "-DEDGE_GTEST_DIR=$stage/googletest-1.15.2" "-DEDGE_ONNXRUNTIME_ROOT=$stage"
cmake --build "$build" -j 6
ctest --test-dir "$build" --output-on-failure
$env:EDGE_MULTIMODAL_CLI="$build/edge_multimodal_cli.exe"
$env:PYTHONDONTWRITEBYTECODE=1
backend/.venv/Scripts/python.exe -m pytest edge/python_eval/tests edge/scripts/tests -q -p no:cacheprovider --basetemp="$d/pyfinal3"
backend/.venv/Scripts/python.exe edge/scripts/soak_test.py --cli-path "$env:EDGE_MULTIMODAL_CLI" --duration-sec 30 --trigger-interval-sec 1 --output-dir "$d/soak30"
$first=(Get-ChildItem "$d/soak30/events/*.mp4")[0]
ffprobe -v error -show_entries stream=codec_name,width,height,nb_frames,sample_rate,channels,duration -of compact $first.FullName
ffmpeg -v error -xerror -i $first.FullName -f null -
backend/.venv/Scripts/python.exe edge/scripts/backflow_event.py --events-dir "$d/soak30/events" --output-dir "$d/backflow30" --event-ids $first.BaseName
```

- CTest 17/17 通过，含 Phase 2 ONNX Golden、Phase 3 背压、后端失败清理、三事件排空与真实 MP4。隔离运行容量 1 的背压测试 100 次通过。队列默认容量 16，满队列、忙锁或停机时立即拒绝，计入 dropped。消费者在提交 MP4 后原子发布 JSON。
- Python 16/16 通过。包括从真实事件包提取 WAV、排序去重、按 ID 筛选、缺字段与空文件检测、训练集读取器验证。首轮发现 ID 过滤集合清空后误选其他事件，已修复并全量重跑。
- HOST 自动选择 ffmpeg_cli。视频使用 `-c:v copy`，原始 PCM16 封装为 AAC。抽检事件 `event_368255461446100` 的 remux_elapsed_ms 为 151.1145，IDR 前滚 5 秒，首包音视频偏差 0 ms，视频 301 包、音频 1001 包。ffprobe 输出如下，整段解码退出码 0。

```text
stream|codec_name=h264|width=160|height=96|duration=10.033333|nb_frames=301
stream|codec_name=aac|sample_rate=16000|channels=1|duration=10.010000|nb_frames=158
```

### HOST 拷机

模拟压缩流约 8 Mbit/s，单调时钟每秒触发一次，完整前后各 5 秒，包含右端点起始包。30.31 秒墙钟时间，21 个事件全部通过 schema 与 MP4 非空检查。结果取自临时目录 soak30 下的 soak_report.json 和 soak_report.md。

| 指标 | 实测 |
|---|---:|
| 入队 / 完成 / 丢弃 / 失败 | 21 / 21 / 0 / 0 |
| 落盘成功率 | 100% |
| Remux Mean / P95 | 164.632 / 173.001 ms |
| GOP 载荷峰值 | 10,033,233 B |
| CLI RSS 起始 / 结束 | 5,488 / 20,276 KiB |
| RSS 增长 / 30 次采样中峰值 | 14,788 / 29,440 KiB |
| 全部 MP4 合计 | 211,206,446 B |

RSS 统计对象为 CLI 进程，包含环缓和快照。第 10.126、16.197、29.346 秒采样分别为 27,616、29,440、18,712 KiB。另测 17 秒 8/8，P95 156.495 ms。中文含空格目录与指定 ffmpeg 路径烟测 1/1。

### 难例回流

ffprobe 确认 WAV 为 pcm_s16le、16000 Hz、单通道、10.010 秒。训练端 `training/whistle_3090/dataset.py` 的 read_points 对实测 CSV 返回 `(5.0,)`。时间取原场次 onset_sec，按同一场次回流。样例省略临时目录前缀。

```csv
hard_negative_time_sec,source_audio,peak_prob,event_id,clip_path
5.0,soak30/events/event_368255461446100.mp4,0.949999988079,event_368255461446100,backflow30/clips/event_368255461446100.wav
```

## 3. 验证边界

- HOST 缺少 FFmpeg C 开发包。原生后端走 libavformat 60+、libavcodec、libavutil，交错写 H.264 和原样 PCM16，开发库可用时启用 NativeMp4 测试。该路径及 MPP SDK 在本机均未编译实跑。
- CLI 使用模拟视频、16 kHz 单声道测试音和周期 TriggerEvent。脚本默认 86400 秒，CLI 按实时节拍运行，10 秒以下按流长缩短前后滚。CLI 封装按恒帧率、连续 PCM16 输入处理。
- Git Bash 执行 `bash -n edge/scripts/deploy_rk3588.sh` 通过。Windows Git Bash 的 `--check-only` 返回 1，该环境 PATH 缺 cmake，缺 librknnrt、librockchip_mpp、libavformat、libavcodec、libavutil、libasound。CLion CMake 已用于 HOST 编译。

## 4. 板端阻塞与复验

待 RK3588、MPP/FFmpeg 开发包和采集设备。下面是板端命令示例，使用板端项目虚拟环境。默认模拟流每 5 秒保存一个约 10 MB 片段，24 小时约 174 GB，输出目录需位于容量足够的介质。脚本 `--start` 可单独后台运行模拟 CLI，采集 RSS 和两份报告时使用下列 soak 命令。

```bash
export EDGE_BUILD_DIR=/tmp/edge03-host-board
bash edge/scripts/deploy_rk3588.sh --check-only
bash edge/scripts/deploy_rk3588.sh --build
backend/.venv/bin/python edge/scripts/soak_test.py --cli-path "$EDGE_BUILD_DIR/edge_multimodal_cli" --duration-sec 86400 --trigger-interval-sec 5 --output-dir /mnt/ssd/edge03-24h
```

## ✅ 本窗口任务已完成 · 下一步指引

EDGE-00 可复核 HOST 事件包及报告。板端需另接入带时间戳的 NV12 DMA 帧，验证 MPP、原生 MP4 音轨与真机音视频偏差，再核对 24h RSS 曲线、零丢失及 P95。
