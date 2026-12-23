# WO-002A 轻量交付报告

## ① 新增文件

- `backend/app/media/__init__.py`：统一导出核心类型与函数。
- `backend/app/media/ffmpeg_utils.py`：可执行文件查找、无 shell 子进程、Windows 隐藏窗口、`MediaError`。
- `backend/app/media/probe.py`：`MediaMetadata` 与视频、音频、图片元数据探测。
- `backend/app/media/waveform.py`：流式单声道 s16le PCM 峰值、无音轨处理、原子 JSON 写入。
- `backend/app/media/clipper.py`：H.264/AAC MP4 精准截片、JPEG 缩略图、源文件覆盖保护、原子发布。
- `backend/app/media/storage.py`：归档命名、Windows 文件名清洗、安全路径、流式 SHA-256 原子写入、单区间 Range 解析。
- `tests/test_media_engine.py`：标准库 unittest，所有媒体和输出在 `TemporaryDirectory` 内隔离，兼容 pytest。
- `docs/reports/WO_002A_REPORT.md`：本报告。

本窗口未修改独占边界外的项目文件；未修改虚拟环境、项目依赖配置、数据库、API、检测器、前端、脚本或旧目录。未写入项目 `data/`。

## ② 实际环境、命令与结果

- Python 3.11.9：`D:/My_project/裁判员数据库/哨声检测/运行资产/上游复现/python311/tools/python.exe`，仅以 `-B` 调用解释器，不修改旧目录。
- Python 3.14.3：`C:/Users/ruxua/AppData/Local/Programs/Python/Python314/python.exe`。
- FFmpeg / FFprobe 9.0.2：`D:/Study/My_project/Project_1/tools/ffmpeg-9.0.2-essentials_build/bin/`，通过 PATH 查找。
- 模块和测试代码仅导入 Python 标准库。两个解释器原本均无 pytest；pytest 9.2.0 仅作为测试运行器安装在系统临时目录，未添加项目依赖。

在项目根目录执行的最终验证命令：

```powershell
& 'D:/My_project/裁判员数据库/哨声检测/运行资产/上游复现/python311/tools/python.exe' -B -m unittest discover -s tests -p test_media_engine.py -v
```

结果：`Ran 26 tests in 6.017s`，`OK`，零跳过。

隔离 pytest 运行器的安装命令（安装时已通过沙箱联网授权）：

```powershell
$pytestTarget = Join-Path ([System.IO.Path]::GetTempPath()) 'referee-wo002a-pytest'
& 'C:/Users/ruxua/AppData/Local/Programs/Python/Python314/python.exe' -B -m pip --disable-pip-version-check install --no-cache-dir --no-compile --retries 0 --timeout 20 --target $pytestTarget pytest
```

本机实际安装位置为 `C:/Users/ruxua/AppData/Local/Temp/referee-wo002a-pytest`。pytest 验证：

```powershell
$env:PYTHONPATH = 'C:/Users/ruxua/AppData/Local/Temp/referee-wo002a-pytest'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
& 'C:/Users/ruxua/AppData/Local/Programs/Python/Python314/python.exe' -B -m pytest tests/test_media_engine.py -q -p no:cacheprovider --noconftest
```

结果：`26 passed, 72 subtests passed in 3.93s`，零失败、零跳过。禁用缓存及其他工单的 conftest，独立验证本工单自带夹具。

真实 FFmpeg 夹具为 6 秒 320×180 / 30fps H.264/AAC MP4（前 3 秒为振幅 0.7 的 3kHz 音调，后 3 秒静音，48kHz 音轨）、无音轨 MP4、PNG 和纯音频 WAV。验证覆盖：

- 元数据字段、纯视频/纯音频/图片、无时长元数据、损坏/缺失媒体。
- 波形音调段峰值 > 0.3、静音段 < 0.05，归一化和四位小数、尾部不足一窗、自定义采样率、JSON 落盘。
- `[1.5, 4.0]` 截片时长误差 < 0.25 秒，首帧与源视频 1.5 秒位置的缩小灰度帧平均像素误差 < 5，H.264/AAC、完整解码、faststart、大小和 SHA-256。
- 超出媒体末尾截断、无音轨/纯音频截片、复制模式、非法时间、JPEG 魔数/尺寸、原片保持不变、失败临时文件清理。
- 文件名非法字符及截短后的保留名、命名、安全路径、原子替换失败保留旧文件、Range 合法与越界边界。

## ③ 契约差异与已知边界

- 无公共函数、字段名或枚举变更。`extract_waveform` 按工单 §3.2 的详细签名返回 `dict`；目录示意中的 `WaveformData` 未另建类型。
- 默认重编码输出 MP4。`reencode=False` 使用流复制，受源关键帧和编码兼容性限制，不承诺帧级精准；精准截片使用默认值。
- 波形窗口按整数采样点取整，`sample_interval_sec` 返回实际窗口间隔；默认仍为 0.1 秒。没有已知时长且没有音轨时，波形时长为 0.0，峰值为空。
- 本机 FFprobe 对单张 PNG 报告 0.04 秒，探针保留该结果；缺失时长信息时返回 `None`，已单独验证该分支。
- 本次验收限于独立媒体模块和合成媒体；素材/Range HTTP 路由由 WO-002B 挂载，检测与截片 API 合拢由 WO-003B 承接。未验证真实比赛录像或浏览器播放，未运行其他并行工单的测试。

## ④ 遗留阻塞项

无。本工单可提交 M1 第 1 并行波次整体验收；其他工单的完成状态由总控窗口核实。
