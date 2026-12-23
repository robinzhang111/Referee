# WO-004 轻量交付报告

## ① 改动/新增文件列表

- 新增 `backend/app/schemas/review.py`：冻结的 `ReviewInput`、`ReviewOut`、`ReviewRevisionOut`、`ClipSearchItem`、`SearchResultOut` 及嵌套响应模型。
- 新增 `backend/app/services/review_service.py`：复盘保存、标签替换、版本快照、批量关联填充、多维检索及 JSON/CSV 导出。
- 新增 `backend/app/api/reviews.py`：接口契约第 8 节全部路由。
- 修改 `backend/app/api/router.py`：挂载复盘、检索与导出路由。
- 修改 `backend/app/services/clip_service.py`、`backend/app/api/clips.py`：片段列表和详情填充已保存复盘，未保存时为 `null`。
- 修改 `backend/app/main.py`：存在 `frontend/dist/index.html` 时托管 `/assets`、根目录静态文件及 SPA 路由；排除 `/api` 和 `/api/*`，防止路径越界。
- 新增根目录 `start.cmd`：固定使用项目 `backend/.venv`，校验 Python >= 3.11，从 8000 顺延寻找空闲端口，健康检查成功后后台打开浏览器，前台运行 uvicorn。
- 新增 `tests/test_reviews_search_export_api.py`：73 项隔离测试。
- 重新生成 `frontend/dist/` 生产产物；未修改前端业务源文件。
- 新增 `docs/reports/WO_004_REPORT.md`：本报告。

现有 `match_service.py` 已准确统计 `review_status='reviewed'`，保留实现并通过 API 保存、状态切换及列表/详情统计测试验证。未修改表结构、Alembic 迁移、依赖、`scripts/`、旧目录、工单、契约或路线图。

## ② 实际执行的 Python/命令与测试结果

- 日期：2026-12-01。
- Python：`D:\My_project\裁判员数据库\referee-review-v2\backend\.venv\Scripts\python.exe`，实测 **3.14.3**，未使用系统旧 Python。
- 沙箱初次运行在 TestClient 初始化的 Windows `socketpair()` / `accept()` 阻塞，已中止；后续 pytest 在支持本机回环连接的授权环境执行，未更改测试隔离或屏蔽用例。

以下 pytest 命令均在项目 `backend/` 执行：

```powershell
.\.venv\Scripts\python.exe -B -m pytest -c pyproject.toml ../tests/test_reviews_search_export_api.py -v
.\.venv\Scripts\python.exe -B -m pytest -v
```

- 实施前：空库 `/api/search/clips` 返回 404，专项首条测试 **1 failed**；实现后通过。
- 专项最终：**73 passed, 1 warning in 17.33s**。
- 全量最终：**277 passed, 1 warning, 167 subtests passed in 102.60s**，退出码 0，零失败、零跳过。
- 唯一警告为既有 `StarletteDeprecationWarning`，提示 TestClient 使用 httpx 的弃用；未屏蔽或更换依赖。
- 专项覆盖冻结字段、默认复盘不落库、同内容重复保存追加版本、历史快照及标签名称留存、标签替换/去重、无效输入及版本写入失败的完整事务回滚、片段关联复盘、比赛复盘计数、跨场全部筛选与交集、标签/执裁角色不重复计数、分页、111 条全量导出、CSV BOM/中文/逗号/引号/换行、临时 dist 的静态资源与 SPA 回退、API JSON 404 和路径越界。
- `start.cmd` 已检查独立 Python 路径、版本门槛、端口顺延、前台 uvicorn 命令及后台浏览器命令；两段 PowerShell 代码通过原生 Parser 语法检查。
- 前端目录执行 `npm run build`：包含 `tsc --noEmit` 与 `vite build`，退出码 0；1608 modules transformed，生产构建成功（4.92s）。
- 前端目录执行 `npm run test`：**2 files, 30 tests passed**，退出码 0（8.82s）。
- 使用同一项目解释器对本次 8 个 Python 文件执行内联 AST 检查（`feature_version=(3, 11)`）、内存编译及行尾空格检查，全部通过；未声称在 Python 3.11 解释器上运行。
- 自动化数据库与文件均位于 `tmp_path`；交付复核时项目根 `data/`、`backend/data/` 均未创建。

## ③ 与工单的差异或已知边界

- 无契约改名或功能范围差异。复盘专用 GET 对现存且未保存的片段返回有效默认 `ReviewOut`，`id=""`、`revision_count=0`，`updated_at` 使用片段创建时间；不会创建复盘行。列表与检索中的未保存复盘为 `null`。
- 每次 PUT 在请求数据库事务内完成复盘 upsert、标签替换及 `version=max_version+1` 的完整快照。重复标签保序去重，输出标签按大类/顺序/名称排序；历史版本按升序返回，适配前端倒序展示。
- JSON 导出为完整 `ClipSearchItem` 数组；CSV 含工单要求的 13 列、UTF-8 BOM 和标准 CSV 引号转义。导出复用检索筛选、不分页，当前在内存生成附件。
- 静态托管仅在创建 app 时发现 dist 的入口文件后启用；使用现有 Settings 数据路径，不增加第二数据库或启动进程架构。
- `start.cmd` 未执行会常驻服务、打开默认浏览器的完整人工流程；浏览器实际弹出、端口占用现场启动及 Ctrl+C 退出留待 M1 联调验收。端口探测与 uvicorn 绑定之间存在短暂竞争窗口，若被其他进程抢占，uvicorn 会报错退出。
- 未使用真实篮球录像做端到端人工复盘；本次交付证据为自动化 API、静态托管、脚本静态检查及前端测试/构建。

## ④ 遗留阻塞项

无本工单阻塞项。交由 `[Gemini] 02 | 后端合拢与复盘检索验收` 独立验收 WO-004 及 M1 第 2 波次；真实前后端与一键启动人工体验由后续 M1 联调窗口验证。
