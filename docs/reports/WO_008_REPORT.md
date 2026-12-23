# WO-008 交付报告

## 1. 改动文件

- 后端新增 `backend/app/schemas/stats.py`、`backend/app/services/stats_service.py`、`backend/app/api/stats.py`，并在 `backend/app/api/router.py` 追加统计路由。
- 新增 `tests/test_stats_api.py`，使用现有 `tmp_path` 夹具验证空库、多标签去重、日期与赛制筛选、岗位与吹罚归属、404 和无效参数。
- 前端新增 `frontend/src/pages/StatsPage.tsx` 和 `frontend/src/__tests__/stats.test.tsx`。更新 `frontend/src/types/api.ts`、`frontend/src/api/index.ts`、`frontend/src/api/mockData.ts`、`frontend/src/App.tsx`、`frontend/src/components/Layout.tsx`、`frontend/src/pages/RefereesPage.tsx`，重建 `frontend/dist/`。
- 新增本报告。

## 2. 实际命令与结果

后端使用 `D:\My_project\裁判员数据库\referee-review-v2\backend\.venv\Scripts\python.exe`（Python 3.14.3、pytest 9.2.0）。从 `backend/` 执行以下命令，使用支持 Windows 本地回环的执行环境，数据仍由临时夹具隔离。

```powershell
$env:PYTHONUTF8='1'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTEST_ADDOPTS='-p no:cacheprovider'
& '.\.venv\Scripts\python.exe' -B -m pytest -v
```

全量 **372 passed、167 subtests passed、零失败、零跳过**，耗时 91.04 秒。保留 1 条既有 Starlette TestClient/httpx 弃用警告。

前端使用 Node.js v24.19.0、npm 11.17.0。在 `frontend/` 执行以下命令，npm 缓存设在临时目录。

```powershell
npx.cmd --no-install tsc --noEmit
npm.cmd run test -- --no-cache --configLoader runner
npm.cmd run build -- --configLoader runner
```

类型检查零错误。Vitest **3 个文件、34 项全部通过**，含看板渲染、赛制筛选、裁判切换、近期比赛导航、标签实际筛选与清除、Mock 实时聚合和真实 API 路径。Vite 构建成功并刷新 `frontend/dist/`。

## 3. 契约与已知边界

- 两个统计端点读取现有表。日期按比赛日计算且包含两端。已复盘与疑难标星分别计数，判罚为空或没有复盘记录的片段计入 `unset`。片段缺少哨声事件时沿用复盘库口径，计为 `manual`。
- 裁判的筛选期场次按比赛 ID 去重，岗位按关联记录计数，吹罚片段按复盘归属计数。嵌套裁判档案的 `match_count` 沿用全期字段，外层 `match_count` 随日期变化。近期最多展示 10 条岗位记录。
- 高频榜合并犯规与违例，取前 10 个标签。点击后通过 `/reviews?tag_id=...` 应用复盘库预设，可清除，既有标签下拉可改选。跳转携带标签 ID，复盘库仍按自身筛选规则查询。
- 图形使用 SVG 和 Tailwind。自动化测试使用临时库及 Mock 数据，真实比赛数据与浏览器人工验收留给 M2 验收。

## 4. 遗留阻塞项

无。交由 `[Gemini] 04 | 性价比模型选型与M2验收` 集中验收。
