# WO-003B 轻量交付报告

## ① 改动/新增文件列表

- 新增 `backend/app/workers/__init__.py`、`backend/app/workers/task_runner.py`：进程内线程池、任务状态快照、每任务多订阅广播、慢订阅合并和退出排空。
- 新增 `backend/app/schemas/analysis.py`：检测器、分析任务、哨声事件请求/响应及枚举、有限时间与窗口参数校验。
- 新增 `backend/app/schemas/clip.py`：单条/批量截片模型，冻结的 `ClipOut`、`ClipWithReviewOut`。
- 新增 `backend/app/services/analysis_service.py`：独立后台 session、检测 pipeline、进度与终态落库、分 run 事件隔离、人工标哨与保留证据的微调。
- 新增 `backend/app/services/clip_service.py`：同步/批量截片、区间中点缩略图、归属校验、失败回滚与文件清理、关联事件状态及最新片段。
- 新增 `backend/app/api/analysis.py`：契约第 6 节全部路由与 SSE，终态立即关闭、心跳、订阅释放及旧状态过滤。
- 新增 `backend/app/api/clips.py`：契约第 7 节全部路由、单区间 HTTP Range、JPEG、片段删除。
- 修改 `backend/app/api/router.py`：挂载上述路由。
- 修改 `backend/app/main.py`：lifespan 创建执行器，退出时等待已排队任务完成，再释放数据库 engine。
- 新增 `tests/test_analysis_and_clips_api.py`：32 项测试，数据库/合成媒体均使用 `tmp_path` 隔离。
- 新增 `docs/reports/WO_003B_REPORT.md`：本报告。

未修改表结构、迁移、依赖配置、虚拟环境、检测插件或媒体引擎；未编辑 frontend、scripts、两个旧目录、工单、接口契约或路线图。

## ② 实际执行的 Python/命令与测试结果

- 日期：2026-12-01。
- Python：`D:\My_project\裁判员数据库\referee-review-v2\backend\.venv\Scripts\python.exe`，实测 **3.14.3**；FastAPI 0.165.0、SQLAlchemy 2.1.9、pytest 9.2.0。没有使用 PATH 中的旧 Python。
- FFmpeg/FFprobe 使用已有 PATH 工具：`D:\Study\My_project\Project_1\tools\ffmpeg-9.0.2-essentials_build\bin\`。
- 以下 pytest 命令工作目录均为项目 `backend/`，在支持 TestClient loopback/socketpair 的授权环境执行，没有安装新依赖。

```powershell
& './.venv/Scripts/python.exe' -B -m pytest -c pyproject.toml ../tests/test_analysis_and_clips_api.py -v
& './.venv/Scripts/python.exe' -B -m pytest -c pyproject.toml ../tests/test_analysis_and_clips_api.py -k sse_ignores -v
& './.venv/Scripts/python.exe' -B -m pytest -v
```

- 实施前：检测器路由测试返回 404，**1 failed**；挂载实现后该测试通过。
- 首轮专项：**31 passed, 1 warning in 23.25s**。
- 首轮全量：**203 passed, 1 warning, 167 subtests passed in 60.59s**。
- 最后复核补充 SSE 竞态回归：先复现数据库已 running、旧订阅缓存仍推送 queued，结果 **1 failed**；过滤旧 queued 状态后，该测试在最终全量中通过。
- **最终全量：退出码 0，204 passed, 1 warning, 167 subtests passed in 67.71s，零失败、零跳过。** 本工单新增的 32 项全部通过，原有用例全通过，未禁用 conftest 或既有测试。
- 唯一警告为既有 `StarletteDeprecationWarning`：TestClient 使用 httpx 的弃用提示；未屏蔽警告或更换依赖。
- 使用同一解释器内联执行 Python 3.11 语法解析、内存编译和行尾空格检查；最终源文件全部通过。实际运行版本是 3.14.3，未在 3.11 解释器运行。
- 最终确认项目根 `data/` 与 `backend/data/` 均未创建。

实测链路：标准库 wave/math 合成 10 秒 WAV（2.0–2.4 秒 / 3200 Hz，6.5–6.9 秒 / 3800 Hz，400 Hz 背景），FFmpeg 封装 H.264/AAC MP4，经 `/media/upload` 上传后真实检测出 2 条哨声，时间误差 < 0.25 秒，自动起点为 fallback。覆盖实时双 SSE 订阅、完成/失败后的单条终态立即关闭、重复分析 run 隔离、自定义前后滚与插件参数、人工标哨/筛选/微调保留原证据、精确冻结响应字段、可探测的 3 秒 MP4、SHA-256、200/206/416 与精确响应字节、JPEG 文件头、批量生成/去重/跳过/强制重复、最新 clip_id、多片段删除后的状态处理、文件缺失与路径越界、归属错误、截片/缩略图/提交失败清理、批量部分失败继续处理、退出排空与关闭后拒绝提交。

## ③ 与工单的差异或已知边界

- 所有规定的 API 路径、响应字段和枚举均保留。单条创建严格返回 `ClipOut`；详情/列表严格返回 `ClipOut + review: null`，不暴露磁盘路径与 SHA-256。复盘内容按工单留待 WO-004。
- 每个分析使用独立 run，保存完整创建请求到 `params_json` 以追溯配置；进度、完成/失败与事件分别通过后台独立 session 提交。`run_type` 三种枚举均按工单第 4 节调用现有 pipeline 生成独立事件，没有增加原地覆盖旧事件的起点重算流程。
- `params` 支持顶层 `pre_roll_sec` / `post_roll_sec`，缺省读取 Settings；支持嵌套 `whistle_params` / `possession_params`。未显式提供 `whistle_params` 时，其余顶层参数透传给哨声插件。
- 人工标哨按 WO-003B 的明确要求使用 `source=manual`、`start_source=manual`，省略窗口时复用 `build_manual_event`，保留计算证据；自动检测兜底仍严格使用 fallback。微调起点保存原始起点/来源及原 AI/兜底证据。
- 时间窗口额外校验不超过素材时长，避免数据库窗口与实际截片不一致。`end_offset_sec` 保留请求的后滚配置，片尾仅裁剪实际建议终点。
- 默认单个后台工作线程，排队执行分析与批量截片；SSE 每订阅最多缓存一条最新进度，不保证回放所有中间帧。分析终态从数据库读取，完成后重连可立即关闭。批量状态保存在进程内快照并记录失败日志；没有新增工单未定义的批量任务查询 API。
- 批量 event_ids 保序去重；提交前及实际执行前均检查 ready 片段。部分失败不撤销已成功片段，剩余事件继续处理，内存任务终态为 failed 并保留错误信息。
- 正常退出会排空线程池；进程强杀后的自动恢复/重试不在本工单范围。SQLite 与文件系统不提供断电/强杀时的跨资源原子事务；正常生成或提交失败会回滚并清理本次文件。
- 未做真实比赛效果、浏览器播放或前后端联调；本次为真实合成媒体与 HTTP/API 验收。
- 交接编号存在文档冲突：WO-003B 第 5 节末尾仍写旧窗口 `04`，现行 `AGENTS.md` / `WINDOW_CHECKLIST.md` 已将 WO-004 并入 `02 | 后端媒体检测与复盘合拢` 并保留窗口 04。交接按现行阶段窗口 02 接续，不修改工单或清单。

## ④ 遗留阻塞项

无本工单阻塞项。可在 `[Codex] 02 | 后端媒体检测与复盘合拢` 接续 WO-004；后端波次整体验收交由 Gemini 窗口 02。
