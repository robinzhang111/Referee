# M8 阶段整体验收报告（ACCEPT_M8）

- **验收日期**：2026-12-16
- **验收范围**：
  - **WO-026**（Codex `02`）：Alembic `0004_add_clip_keyframes` 迁移、`clip_keyframes` ORM/CRUD API、孤儿体检白名单、ZIP 教学包纳入 `keyframes/*.png` 与 3 档哨声灵敏度预设（`conservative` / `balanced` / `sensitive`）
  - **WO-027**（Codex `06`）：离线自包含可打印「赛后执裁复盘简报（HTML/PDF）」后端引擎（`GET /api/matches/{match_id}/report` 与 `GET /api/export/report`，Base64 内嵌缩略图与关键帧标注图 + XSS 转义 + `window.print()`）
  - **WO-028**（Antigravity）：前端真实使用体验抛光、Canvas 定格画面标注器与报告导出联动
- **验收结论**：**✅ 全部通过（PASS）**

---

## 1. 验收实测结果汇总

| 验收项 | 执行命令 | 结果 |
|---|---|---|
| Python 依赖完整性 | `backend/.venv/Scripts/python.exe -m pip check` | **PASS**（No broken requirements found） |
| 后端全量测试 | `backend/.venv/Scripts/python.exe -B -m pytest -q -p no:cacheprovider` | **PASS**（**510 passed**, 167 subtests passed, 0 failed） |
| 前端类型检查 | `npx.cmd --no-install tsc --noEmit` | **PASS**（0 errors） |
| 前端单测 | `npm.cmd run test -- --no-cache --configLoader runner` | **PASS**（**9 files / 56 passed**, 0 failed） |
| 前端生产构建 | `npm.cmd run build -- --configLoader runner` | **PASS**（`dist/` 构建成功，3.82s） |
| 活体独立 `uvicorn` E2E 冒烟 | `backend/.venv/Scripts/python.exe -B scripts/e2e_smoke.py` | **PASS**（13/13 checks passed，`uvicorn_exit_code: 0`，临时目录已自动清理） |

---

## 2. 总控集成修复记录

1. **后端迁移测试版本对齐（`tests/test_perf_and_stability.py`）**：
   - `WO-026` 新增 Alembic `0004_add_clip_keyframes` 后，原 `test_query_indexes_upgrade_and_downgrade` 中 `migrate(command.upgrade, "head")` 断言 `alembic_version == "0003"` 过时。已修正为明确升级至 `"0003"` 后验证 `0003` 索引与回滚，全量 510 项测试通过。
2. **前端 Mock 路由优先级修复（`frontend/src/api/mockData.ts`）**：
   - 将 `clips` 路由创建片段的条件收紧为 `if (!key && method === 'POST')`，避免拦截 `POST /api/clips/{id}/keyframes` 标注帧上传请求。

---

## 3. WO-028 前端交付清单

- **视觉与导航抛光**：
  - 修复 `styles.css` 中 `.search-field:has(svg) input:not([type="checkbox"]):not([type="range"])` 特异性被覆盖导致放大镜图标与搜索占位文字重叠的问题。
  - 将顶栏 `Mock 模式` 开关移出 `Layout.tsx`，收纳至 `MaintenancePage.tsx`「开发者与联调选项」卡片。
  - `MatchesPage.tsx` 新增可一键关闭且 `localStorage` 持久化的 3 步快速上手引导条，并在每张比赛卡片底部提供直达 `去截片` / `去复盘` / `查看档案` 入口；`ReviewLibraryPage.tsx` 支持读取 `?match_id=` 自动筛选。
- **工作台效率提升**：
  - `TargetedSearch.tsx` 与 `WorkbenchPage.tsx` 接入 3 档哨声灵敏度（`宁漏勿误 / 均衡 / 宁多勿漏`）。
  - `WorkbenchPage.tsx` 新增 `I` / `O` 快捷键设入/出点，生成片段后在提示条内直接提供 `立即打开复盘` 按钮；`WaveformTimeline.tsx` 支持双击波形快速框选 `[t-6, t+3]` 区间。
- **Canvas 定格标注与连续复盘**：
  - 新增 `frontend/src/components/KeyframeAnnotator.tsx`：支持抓取当前暂停视频帧，在 Canvas 上绘制红/青/黄三色圆圈、箭头、方框，支持撤销、清空与标注说明并导出 PNG 上传至 `/api/clips/{id}/keyframes`。
  - `ReviewDrawer.tsx` 新增 `定格标注当前帧`、关键帧画廊展示与删除，以及跨场复盘时的 `保存并下一条` 快捷流转按钮。
- **赛后复盘简报入口**：
  - `MatchDetailPage.tsx` 接入 `复盘报告 (HTML/PDF)` 按钮（`/api/matches/{id}/report`），`ReviewLibraryPage.tsx` 接入 `导出复盘报告` 按钮（`/api/export/report`）。
- **新增测试**：`frontend/src/__tests__/uxPolishAndAnnotator.test.tsx`（4 项端到端交互用例，全绿）。
