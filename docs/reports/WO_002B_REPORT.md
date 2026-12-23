# WO-002B 轻量交付报告

## ① 改动/新增文件列表

- `backend/pyproject.toml`：补充 `python-multipart`，安装至现有 `backend/.venv`。
- `backend/app/config.py`：新增 `files_dir` 属性。
- `backend/app/main.py`：启动时创建 `files/{matches,clips,exports}`。
- `backend/app/schemas/media.py`：素材、上传结果、列表、更新与波形响应模型。
- `backend/app/services/media_service.py`：流式归档与 SHA-256、同场去重、归档命名、单记录表替换、探针/波形、失败回滚与文件清理。
- `backend/app/api/media.py`：素材列表/上传/更新/删除、单区间 Range 流播放、中文附件下载、波形路由。
- `backend/app/api/router.py`：挂载素材路由。
- `backend/app/services/match_service.py`：删除比赛提交后清理对应素材与片段目录。
- `backend/app/api/matches.py`：删除比赛调用上述服务，并传入应用配置。
- `tests/test_media_api.py`：新增 28 项 HTTP 与真实合成媒体测试，数据库与文件使用 `tmp_path` 隔离。
- `docs/reports/WO_002B_REPORT.md`：本报告。

## ② 实际执行的 Python/命令与测试结果

- 日期：2026-12-01。
- Python：`D:\My_project\裁判员数据库\referee-review-v2\backend\.venv\Scripts\python.exe`，版本 `3.14.3`；未使用 PATH 中的旧 Python。
- FFmpeg/FFprobe：从 PATH 实际调用 `D:\Study\My_project\Project_1\tools\ffmpeg-9.0.2-essentials_build\bin\` 中的可执行文件。
- 以下命令工作目录均为项目 `backend`。

```powershell
& '.\.venv\Scripts\python.exe' -m pip install python-multipart --index-url https://pypi.org/simple --retries 0 --timeout 20
& '.\.venv\Scripts\python.exe' -m pip check
& '.\.venv\Scripts\python.exe' -B -m pytest -c pyproject.toml ../tests/test_media_api.py -v
& '.\.venv\Scripts\python.exe' -B -m pytest -v
```

- 依赖安装：`Successfully installed python-multipart-0.0.34`。
- 依赖检查：退出码 `0`，`No broken requirements found.`。
- 修改前复现：新增的单项素材列表测试返回 `404`，结果 `1 failed`，确认路由尚未实现。
- 媒体 API 专项：`28 passed, 1 warning in 12.85s`，零失败、零跳过。
- 最终全量：退出码 `0`，`172 passed, 1 warning, 167 subtests passed in 39.72s`，零失败、零跳过。包含当前工作区全部测试，以及本次新增 28 项；当前还包含其他窗口新增的 `test_benchmark_whistle.py`，未修改该文件。
- 唯一警告为既有 `StarletteDeprecationWarning`：Starlette TestClient 使用 httpx 的弃用提示；未屏蔽警告或更换测试依赖。
- 沙箱内 TestClient 首项测试挂起，终止该次项目 pytest 后，在授权环境完成复现与最终验证；依赖安装也在授权联网环境完成。

测试现场使用真实 FFmpeg 合成 4 秒、320×240、30 fps 的 H.264/AAC MP4（3 kHz 音频），并生成无音轨 MP4、WAV、红/蓝 PNG 与 JPEG。覆盖元数据和 SHA-256、波形 JSON 与有效峰值、同场去重及跨场独立入库、同/异扩展名和相同内容的记录表替换、探针/波形/数据库提交失败清理并保留旧记录表、视频编号冲突保护、完整 200/固定与开放及尾部 206/越界或非法 416、精确响应字节、中文附件头、PATCH 部分更新及 null 拒绝、缺失文件、素材与比赛级联删除及片段/缩略图清理、路径越界拒绝。

测试后确认项目根 `data/` 与 `backend/data/` 均未创建。

## ③ 与工单的差异或已知边界

- 表名、字段、枚举与 API 路径未改名；未修改表结构，无需新增迁移。
- 为实现比赛删除清理，额外修改现有 `backend/app/api/matches.py`，仅将删除操作转交 `match_service` 并传入配置。
- `doc` 可接收非音视频的普通文档，跳过 FFprobe，媒体元数据返回 `null`，音轨/波形标志为 `false`；视频、音频和记录表图片均实际探测。
- 同扩展名记录表替换遇到归档文件名占用时，在归档名后追加素材 ID，避免覆盖旧文件；新文件落盘并提交数据库后才删除旧文件。同内容记录表按替换处理，其余同场同 SHA-256 返回原记录及 `200 duplicate=true`。
- 上传、替换和删除在服务内先提交数据库，再清理旧文件。常规入库失败会回滚并清理本次文件；SQLite 与文件系统之间不提供断电/进程强杀时的跨资源事务保证。
- 未进行真实比赛录像、浏览器播放或前端联调；本工单验证范围为真实合成媒体和 HTTP API。
- 本窗口未编辑 `frontend/`、`scripts/`、`backend/app/detectors/`、两个旧目录、接口契约、工单或路线图；工作目录无 Git 仓库，未使用 Git diff 声称证明其他窗口零变更。

## ④ 遗留阻塞项

无。WO-002B 可交接 `[Codex] 03B | 检测队列SSE与截片API合拢`；M1 整体验收由 Gemini 对应窗口执行。
