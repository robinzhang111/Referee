# WO-006A 交付报告

## ① 新增文件

- `scripts/benchmark_whistle.py`：独立 CLI；复用现有注册表、哨声子进程适配器和媒体探针，读取 JSON/CSV 标注，计算全部约定指标及一对一明细，输出 Markdown/JSON。
- `tests/test_benchmark_whistle.py`：标准库 unittest，兼容 pytest；所有生成的音频、标注、worker、报告均在 `TemporaryDirectory` 提供的 `tmp_path` 中创建并清理。
- `docs/reports/WO_006A_REPORT.md`：本报告。

本窗口仅写入以上三个文件，未修改 backend、frontend、旧库导入脚本、旧目录、依赖或项目规划。执行时关闭字节码及 pytest 缓存写入。

## ② 实际环境、命令与测试结果

- 执行目录：`D:\My_project\裁判员数据库\referee-review-v2`。
- Python：`D:\My_project\裁判员数据库\referee-review-v2\backend\.venv\Scripts\python.exe`，实际版本 **3.14.3**；pytest **9.2.0**。未使用 PATH 中的 Python 3.8.15，未安装任何包。
- FFmpeg/FFprobe：调用 PATH 中已有的 `D:\Study\My_project\Project_1\tools\ffmpeg-9.0.2-essentials_build\bin\ffmpeg.exe`、同目录 `ffprobe.exe`。

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
& 'backend/.venv/Scripts/python.exe' -B -m unittest discover -s tests -p test_benchmark_whistle.py -v
& 'backend/.venv/Scripts/python.exe' -B -m pytest tests/test_benchmark_whistle.py -q --noconftest -p no:cacheprovider
& 'backend/.venv/Scripts/python.exe' -B scripts/benchmark_whistle.py --help
```

- unittest：**16 tests，5.236s，OK，零失败、零跳过**。
- pytest：**16 passed，62 subtests passed，4.64s，零失败、零跳过**。使用 `--noconftest` 隔离其他工单的应用/数据库 fixture；本工单不访问数据库。
- `--help`：退出码 0，CLI 参数与工单一致。
- 同一解释器通过内联脚本执行 `ast.parse(..., feature_version=(3, 11))`、内存编译、基于 `sys.stdlib_module_names` 的导入审计和行尾空格检查：脚本与测试均通过，仅导入标准库及既有本地模块。

实际测试覆盖：

- 10 秒 WAV，2.0 秒/3200 Hz、6.5 秒/3800 Hz 各含 0.4 秒哨音，并含 400 Hz 背景音。JSON/CSV 两种标注均得到 **2 TP / 0 FP / 0 FN，precision=recall=f1=1.0，fp_per_hour=0.0**；时间误差均不超过 0.25 秒，RTF 精确按实测耗时除以 10 秒。
- 独立数值用例验证全部计数、P/R/F1、360 FP/h、均值/中位误差 0.1875 秒及 RTF 0.2；覆盖重复预测、重复 GT、单预测不可匹配两个 GT、容差边界、零容差、空集合与非法输入。
- 临时真实 Python worker 与基线同次评测；重复 `--subprocess-cmd` 注册两个外部名称。验证带中文和空格的 Windows 路径、JSON 参数往返、Markdown/JSON 落盘；外部结果 **2 TP / 1 FP / 0 FN，precision=2/3，recall=1，f1=0.8，fp_per_hour=360**。
- 验证多注册模型的参数、计时独立；未知检测器、非哨声检测器、重复名称、非法标注、未知/非正时长、越界时间及 worker 退出码 7 明确报错。输出路径禁止覆盖媒体/标注，Markdown 与 JSON 路径必须不同；失败 worker 不生成成功报告。

## ③ 契约差异与已知边界

- 无功能删减。工单示例使用 `ratio_threshold`，现有基线使用 `whistle_ratio_threshold`；脚本兼容前者，转换后传入既有检测器，并在报告 `params` 中保存含默认值的实际参数。两种名称同时指定时报错；未修改检测器契约。
- 匹配采用工单允许的全局最近邻贪心：按绝对误差、GT 时间索引、预测时间索引确定顺序；每个事件最多使用一次。拥挤事件可能存在 TP 更多的其他匹配，本工具不宣称全局最优匹配。
- JSON 顶层保存输入路径、真实时长、容差、匹配策略与 `detectors` 映射。每个检测器保存版本、实际参数、外部命令 argv（内置为 null）及全部约定指标。`matched_pairs` 项含 `gt_time_sec`、`pred_time_sec`、`abs_error_sec`；误报/漏报列表为秒数。没有 TP 时，两项误差统计为 **null**，避免表示成零误差；P/R/F1 按契约零除返回 0.0。
- `--detectors` 默认基线，接受多个名称；每个 `--subprocess-cmd NAME=COMMAND` 自动加入本次评测，不改写全局注册表。Windows 使用标准库 ctypes 调用系统命令行解析函数，其他平台使用 shlex；不通过 shell 执行。worker 沿用现有 JSON 协议及 60 秒超时，版本记为 `unversioned`。
- Markdown 默认打印到 stdout；两个输出文件选项均可单独或同时使用，父目录需已存在。RTF 只计 `detect()`，包括音频解码或 worker 启动；不计探针、读标注、匹配和报告写入。未知/非正时长拒绝评测，不推算时长。
- 未运行真实篮球录像或真实外部 AI 模型，未作模型选型结论；未执行其他工单测试或全项目联调。Python 3.11 仅检查语法兼容，实际运行使用 3.14.3。

## ④ 遗留阻塞项

无本工单阻塞项。真实录像、人工标注及候选模型接入后的性能横评，留给总控安排的模型选型与阶段验收窗口。
