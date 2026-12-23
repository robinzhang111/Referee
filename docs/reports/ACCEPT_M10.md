# M10 阶段整体验收报告（性能提速、大视频直连与裁判体验升级）

- **验收日期**：2026-12-20
- **验收人**：Antigravity（总控 `00`）
- **涵盖工单**：
  - **WO-033**（Codex `06`）：哨声推理帧级打分曲线磁盘缓存 + 灵敏度毫秒级瞬切 + CPU 核数自适应 ORT 线程（[WO_033_REPORT.md](WO_033_REPORT.md)）
  - **WO-034**（Codex `02`）：Alembic `0006` 本机大视频「免复制直连入库」API（`POST /api/matches/{match_id}/media/link`）+ 外部原片零误删保护（[WO_034_REPORT.md](WO_034_REPORT.md)）
  - **WO-035 + 体验升级**（Antigravity）：复盘抽屉快捷 `-2s / +2s` & 当前点设起止一键重切、比赛详情页「关联本机大视频（免复制）」与 Mock 联调；叠加 4 项用户视角体验升级（可折叠分组侧边栏、可展开 AI 识别过程进度条 `ProcessBar`、复盘库带实时数量统计的快捷筛选芯片、宽屏/投影自适应缩放 `uiScale`）

---

## 1. 验收结论

**准予通过（M10 全项 `✅ 已验收`）。**

---

## 2. 逐项核验结果

### 2.1 WO-033（哨声帧级打分缓存与 CPU 线程自适应）
- **实现核查**：
  - `backend/app/detectors/whistle_cache.py` 使用 `np.savez_compressed` + 独立 `.tmp` 文件与 `os.replace` 原子发布，`np.load(..., allow_pickle=False)` 防反序列化风险；以文件大小、`mtime_ns`、头尾 64KB 采样摘要、模型实际 SHA-256、检测器、类别索引与窗口配置生成缓存键，损坏时安全回退冷扫。
  - `whistle_onnx.py` 与 `whistle_hybrid.py` 共享 ONNX 帧级曲线缓存；冷扫按 CPU 核数自动选择 `1–4` 个 ORT 线程。
- **性能实测**（本机微调版 `frame_mn10` + 74.3s 真实 WCBA 录像）：
  - 禁用缓存单档耗时 `580–628 ms`；命中缓存切换 `conservative / balanced / sensitive` 仅需 **12.8–13.6 ms**（中位数），且三档候选结果、时长、置信度与证据与冷扫完全一致。
  - 135,000 点（90 分钟等价）合成曲线命中中位数 **22.98 ms**（最大 32.27 ms）。

### 2.2 WO-034（本机大视频免复制直连入库与零误删保护）
- **实现核查**：
  - 迁移文件 `backend/alembic/versions/0005_add_media_source_mode.py` 实际修订号为 `0006`（父版本 `0005`），为 `media_files` 新增 `source_mode`（`managed` / `linked` 枚举校验，默认 `managed`）与 `external_path`。
  - 新增 `POST /api/matches/{match_id}/media/link`，校验本机文件存在且位于系统文件目录和数据目录之外，头尾采样指纹同场快速去重，波形按需惰性缓存。
  - 删除单条素材、删除整场比赛、维护清理均严守**绝不删除用户磁盘上的外部原片**；若原片被移走，读取时返回明确中文 404 提示。
- **总控合拢修复**：
  - 同步更新了超出 WO-034 独占写入边界的 3 处既有旧测试断言：
    1. `tests/test_schema_and_seed.py`（`alembic_version == "0006"`）
    2. `tests/test_targeted_search_and_end_api.py`（`alembic_version == "0006"`）
    3. `tests/test_media_api.py`（媒体精确响应字段集合补充 `source_mode` 与 `external_path`）

### 2.3 WO-035 与 4 项用户视角体验升级（前端）
- 复盘抽屉 `ReviewDrawer.tsx` 新增 4 枚一键微调重切按钮（`开头提前 2 秒`、`结尾延后 2 秒`、`当前点设为起点`、`当前点设为终点`）。
- 比赛详情页 `MatchDetailPage.tsx` 新增「关联本机大视频（免复制）」弹窗与 `本机直连` 徽章，完整对接 `POST /api/matches/{id}/media/link` 与 Mock 模式。
- 新增可折叠分组左侧导航栏（`核心工作区` / `档案与管理`）、`WorkbenchPage.tsx` 可展开 AI `ProcessBar`、`ReviewLibraryPage.tsx` 实时计数快捷筛选芯片及 `uiScale.ts` 宽屏/投影自适应缩放。

---

## 3. 自动化与真实联调验证记录

| 验证项 | 执行命令 / 范围 | 结果 |
|---|---|---|
| Python 依赖一致性 | `backend\.venv\Scripts\python.exe -m pip check` | `No broken requirements found.` |
| M10 专项回归 | `test_whistle_cache.py` + `test_media_link_import.py` + 3 个同步断言测试文件 | **74 passed, 0 failed** (31.66s) |
| 后端全量回归 | `pytest -q -p no:cacheprovider ..\tests tests` | **538 passed, 167 subtests passed, 0 failed** (218.58s) |
| 前端类型检查 | `npx.cmd --no-install tsc --noEmit` | **0 errors** |
| 前端单测套件 | `npm.cmd run test -- --no-cache --configLoader runner` | **9 test files / 58 passed, 0 failed** (13.11s) |
| 前端生产构建 | `npm.cmd run build -- --configLoader runner` | **built in 3.50s** (`frontend/dist/`) |
| 真实独立 `uvicorn` E2E 冒烟 | `scripts/e2e_smoke.py` | **13/13 checks passed** (`status: passed`, `uvicorn_exit_code: 0`) |
| 本机工作库平滑升级 | `alembic upgrade head && alembic current` | **`0006 (head)`** |

---

## 4. 下一步建议

- 当前主线 M1–M8 与 M10 已全部验收闭环；仅剩 M9 的 **`WO-029`**（Codex `08`，Windows 零依赖便携绿色包构建器）待交付验收。
- 待 `WO-029` 完成后，可直接将最新 `frontend/dist/` 与微调版 `models/frame_mn10.onnx` 一键打入绿色便携包，分发给其他裁判员开箱即用。
