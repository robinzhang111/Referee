# WO-003A 交付报告

## ① 新增文件

- `backend/app/detectors/__init__.py`：公共导出。
- `backend/app/detectors/schemas.py`：工单规定的 5 个数据结构。
- `backend/app/detectors/base.py`：哨声与进攻起点 ABC；统一 `info` 与 `detect` 接口。
- `backend/app/detectors/registry.py`：按名称注册、获取、按种类列出；默认注册 `baseline_narrowband` 与 `fallback_window`。
- `backend/app/detectors/whistle_baseline.py`：流式 ffmpeg PCM 解码、32 ms 帧/16 ms 步长、Goertzel 频点组、能量与持续时长门控、相邻段合并及进度回调。
- `backend/app/detectors/possession_fallback.py`：兜底起点插件与仅供测试的 Mock AI。
- `backend/app/detectors/pipeline.py`：自动串联与人工点哨复用函数；合法 AI 起点保留，否则诚实降级并保存原建议证据。
- `backend/app/detectors/subprocess_adapter.py`：通用基类及音频/起点适配器；一行 UTF-8 JSON 输入、JSON 列表输出、超时及错误处理。
- `tests/test_detectors.py`：标准库 unittest 测试，兼容 pytest；所有音视频和 worker 均在 `TemporaryDirectory` 中生成及清理。
- `docs/reports/WO_003A_REPORT.md`：本报告。

本窗口仅在上述独占边界内写入文件；未修改 `backend/.venv`、`pyproject.toml`、db、api、main、media、frontend、scripts、规划/契约文件及旧目录。未创建项目依赖配置或持久测试缓存。

## ② 实际环境、命令与结果

- 执行目录：`D:\My_project\裁判员数据库\referee-review-v2`。
- Python：`C:\Users\ruxua\AppData\Local\Programs\Python\Python314\python.exe`，实测 **3.14.3**。没有执行 PATH 中的旧 Python 3.8.15。
- ffmpeg：`D:\Study\My_project\Project_1\tools\ffmpeg-9.0.2-essentials_build\bin\ffmpeg.exe`，`ffmpeg -version` 实测 **9.0.2**；仅执行该现有工具。

```powershell
& 'C:/Users/ruxua/AppData/Local/Programs/Python/Python314/python.exe' -B -m unittest discover -s tests -p test_detectors.py -v
```

最终结果：**Ran 21 tests in 4.568s / OK，零失败、零跳过**。

同一解释器在临时目录安装 pytest 9.2.0，仅作为验收运行器。安装参数为 `--no-compile --no-cache-dir --target <TemporaryDirectory>`，设置 `PYTHONDONTWRITEBYTECODE=1` 与 `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`；通过临时 `PYTHONPATH` 执行：

```powershell
& 'C:/Users/ruxua/AppData/Local/Programs/Python/Python314/python.exe' -B -m pytest tests/test_detectors.py -q --noconftest -p no:cacheprovider
```

最终结果：**21 passed, 33 subtests passed in 4.22s，零失败、零跳过**。临时测试环境退出时已删除；没有向项目虚拟环境或依赖文件安装/登记任何包。

其他实际检查：同一 Python 执行内联 `ast.parse(..., feature_version=(3, 11))`、内存 `compile`、`sys.stdlib_module_names` 导入审计和行尾空格检查，8 个插件文件及测试文件全部通过，无字节码写入。

实测覆盖：

- 10 秒 WAV 中 2.0–2.4 秒 / 3200 Hz 与 6.5–6.9 秒 / 3800 Hz 两处哨声恰好检出 2 条；均满足时间误差 < 0.25 秒、置信度 `(0, 1]`，且峰值频率误差 < 50 Hz。
- 静音、纯 300 Hz、固定种子宽带噪声、低于绝对能量阈值的窄带音均为 0 条；覆盖频带边界/组间频率、短音/过长音排除、合并间隔及可调门槛。
- 实际生成带 AAC 音轨的 MP4，经过 ffmpeg 解码及 pipeline 后正确检出并截断片尾窗口。
- unknown、未启用起点插件、无效 AI 时间、显式兜底插件均标记 fallback；有效 AI 起点保留，人工起点仅在人工构建路径采用。覆盖自定义前后滚、进度回调、无音轨与解码失败。
- 当前 Python 启动真实临时 worker，验证 Unicode 路径和参数 JSON 往返、两类适配器、超时、退出码 7、无效 JSON/响应结构及缺失命令。
- 新增严格 JSON 序列化断言后，先复现无效 AI 时间 NaN/Infinity 被保留为非标准 JSON 数值的问题；修复为字符串证据后，全套测试通过。

## ③ 契约差异与已知边界

- 工单规定的文件名、数据字段、插件名称/版本与来源枚举均保留；未接入数据库、API、任务队列或截片引擎。
- 起点插件调用约定为 `detect(ctx, whistle_time_sec, params=None, on_progress=None)`；子进程起点请求在共同字段外增加 `whistle_time_sec`，响应要求恰好一个建议对象的列表。音频响应为候选对象列表。
- 自动 pipeline 仅接受合法的 `ai_possession` 起点；unknown、非法时间及其他来源均用顶层 `pre_roll_sec` 重算 fallback，保留 `fallback_reason`、`pre_roll_sec`、`raw_possession_evidence` 及原时间/来源。插件执行异常向上报告，不伪装成 unknown。
- `suggested_end_sec` 裁剪到片尾；`end_offset_sec` 保存请求的 `post_roll_sec`（默认 3.0），便于追溯配置。人工点哨的置信度为 `None`，其自动兜底起点仍标记 fallback。
- Goertzel 使用覆盖 2400–4500 Hz 的相邻 DFT 频点，按 175 Hz 间隔分组，避免稀疏单频探针的盲区；背景对照为 200–1200 Hz。默认参数为 `whistle_ratio_threshold=0.55`、`min_snr_db=6.0`、`min_rms=0.01`、`min_duration_sec=0.12`、`max_duration_sec=3.0`、`merge_gap_sec=0.35`。先做连续段时长门控再合并，合并后超过最大时长也排除。
- 置信度是启发式频带能量占比，不是校准概率。频率落在同一窄带的非哨声音源仍可能误报；未宣称真实比赛检测精度，未使用真实比赛录像验收。
- Mock AI 不进入默认注册表；外部模型仅用临时 worker 验证协议，未安装或运行 ONNX/PyTorch 等模型。
- 实际运行版本为 Python 3.14.3；Python 3.11 仅做语法兼容检查，没有在 3.11 解释器上运行。
- 首次 pytest 因并行出现的 `tests/conftest.py` 导入 FastAPI 而失败；没有修改该文件或安装应用依赖，改用 `--noconftest` 完成本工单独立测试。未运行其他工单测试或全项目集成验收。

## ④ 遗留阻塞项

无本工单阻塞项。交付到 M1 波次 1 整体验收；数据库/API/任务队列/SSE/截片串联留给后续 WO-003B，真实比赛效果留给阶段验收与模型评估。
