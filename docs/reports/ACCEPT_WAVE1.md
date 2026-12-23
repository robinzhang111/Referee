# M1 第 1 并行波次整体验收报告（ACCEPT_WAVE1）

- **验收窗口**：`01 | 第1并行波次整体验收`
- **验收日期**：2026-12-01
- **验收范围**：`WO-001`、`WO-002A`、`WO-003A`、`WO-005`、`WO-008A`
- **最终结论**：**✅ 全部通过（GO），准予放行进入 M1 第 2 波次（后端合拢与联调）**

---

## 1. 独立复验命令与实测结果

本验收窗口未直接采信子报告结论，而是在 `D:\My_project\裁判员数据库\referee-review-v2` 独立复跑了全部后端、脚本与前端验证：

| 验证项 | 执行命令 | 实测结果 |
| :--- | :--- | :--- |
| 后端依赖完整性 | `backend\.venv\Scripts\python.exe -m pip check` | `No broken requirements found.`（exit 0） |
| 后端 + 媒体 + 检测器 + 迁移脚本全量测试 | `backend\.venv\Scripts\python.exe -B -m pytest -v`（目录：`backend/`） | **128 passed, 105 subtests passed, 1 warning in 23.05s**（零失败、零跳过） |
| 前端 TypeScript 类型检查 | `npx tsc --noEmit`（目录：`frontend/`） | 零类型错误（exit 0） |
| 前端单元测试（Vitest） | `npm run test`（目录：`frontend/`） | **1 test file, 14 passed (14) in 6.05s**（零失败、零跳过） |
| 前端生产构建（Vite） | `npm run build`（目录：`frontend/`） | 1606 modules transformed，构建成功（3.10s），产物落盘 `frontend/dist/` |

> **关于 `WO_008A_REPORT.md` 中提到的整库测试停滞项**：已在本次验收中查明原因。Windows 沙箱默认限制 `asyncio` loopback `socketpair()` 初始化，导致 Starlette `TestClient` 挂起；在授权环境执行相同命令时，含 `test_health_and_settings_environment` 在内的 128 项测试全部快速通过，**无代码缺陷**。

---

## 2. 分工单验收核对表

| 工单 | 验收要点核查 | 交付报告 | 结论 |
| :--- | :--- | :--- | :---: |
| **WO-001** | 独立 `backend/.venv`（Python 3.14.3）、11 表 SQLAlchemy + Alembic 迁移、WAL + FK 开启、18 项犯规 + 11 项违例精确 Seed、比赛/裁判/标签/在线备份恢复 API 全部符合 `API_CONTRACT.md`；3v3 拒绝 U2、PATCH 显式 null 拒绝、内置标签保护均通过测试。 | [WO_001_REPORT.md](WO_001_REPORT.md) | **PASS** |
| **WO-002A** | 纯标准库 + FFmpeg 9.0.2 实现探针、流式波形峰值 JSON、H.264/AAC 精准截片、JPEG 缩略图、归档命名清洗、安全路径防穿越、原子流式写盘与单区间 HTTP Range 解析；26 项用例 + 72 subtests 全部通过。 | [WO_002A_REPORT.md](WO_002A_REPORT.md) | **PASS** |
| **WO-003A** | 纯标准库实现 `WhistleDetector` / `PossessionStartDetector` 抽象协议、注册表、窄带 Goertzel 哨声基线、`fallback_window` 兜底降级与子进程适配器；非合法 AI 起点诚实降级为 `fallback` 并保留证据；21 项用例 + 33 subtests 全部通过。 | [WO_003A_REPORT.md](WO_003A_REPORT.md) | **PASS** |
| **WO-005** | React 19 + Vite 7 + TS 5.9 + Tailwind 4 工作台，完整覆盖比赛管理、详情与素材、Canvas 波形时间轴截片台、跨场复盘检索库、裁判管理与 Mock 切换；类型检查、14 项单测与生产构建全部通过，且报告已记录真实浏览器端验收结果。 | [WO_005_REPORT.md](WO_005_REPORT.md) | **PASS** |
| **WO-008A** | 纯标准库离线只读迁移脚本 `scripts/import_legacy_library.py`，校验 `application_id` 与 `user_version=3`，使用 `mode=ro&immutable=1` + WAL 检查保护旧库只读，保留 ID、拆分 `CC/U1/U2` 裁判、SHA-256 校验与幂等重跑；18 项用例全部通过。 | [WO_008A_REPORT.md](WO_008A_REPORT.md) | **PASS** |

---

## 3. 跨模块契约一致性与边界合规核查

1. **枚举与数据模型一致性**：核对 `backend/app/db/models.py`、`backend/app/schemas/*.py`、`backend/app/detectors/schemas.py`、`frontend/src/types/api.ts` 与 `docs/API_CONTRACT.md`，11 组通用枚举（`match_format`、`official_role`、`media_type`、`run_type`、`run_status`、`event_source`、`start_source`、`event_status`、`clip_status`、`review_status`、`call_result`）完全一致。
2. **路由与前缀一致性**：`backend/app/api/router.py` 统一挂载 `/api` 前缀；`frontend/src/api/index.ts` 与 `client.ts` 的所有请求路径、查询参数与 HTTP 方法与 `API_CONTRACT.md` 严格对齐。
3. **内置标签一致性**：`backend/app/db/seed.py` 精确包含 18 项犯规 + 11 项违例，与前端 `WO-005` 展示顺序及名称一致。
4. **独占边界与目录洁净度**：5 个并行工单严守独占写入目录，零文件冲突；项目根目录仅包含 `backend/`、`docs/`、`frontend/`、`scripts/`、`tests/` 及根说明文件，未产生 `data/` 运行脏数据；旧目录 `比赛资料库` 与 `哨声检测` 全程只读未修改。

---

## 4. 第 2 波次合拢注意事项（交接给总控与波次 2 工单）

以下 3 项非阻塞契约细化建议，供总控窗口在签发 `WO-002B`、`WO-003B`、`WO-004` 工单时显式写入，以确保前后端一次联调通过：

1. **复合响应字段对齐（`WO-003B` & `WO-004`）**：`API_CONTRACT.md` 未展开 `ClipOut`、`ClipWithReviewOut` 与 `ClipSearchItem` 的完整字段，建议按 `frontend/src/types/api.ts` 当前约定直接冻结：
   - `ClipOut`：`{ id, match_id, media_id, whistle_event_id, title, start_sec, end_sec, status, created_at }`（可按需附加 `stream_url` / `thumbnail_url`）。
   - `ClipWithReviewOut`：`ClipOut` + 可选 `review: ReviewOut | null`。
   - `ClipSearchItem`：`{ clip: ClipOut, match_brief: { id?, match_date, event_name, home_team, away_team }, whistle_event_brief: { whistle_time_sec, start_source } | null, review: ReviewOut | null }`。
2. **依赖告警记录**：当前全量 `pytest` 存在 1 条来自 `fastapi.testclient` 的 `StarletteDeprecationWarning`（提示 `httpx` 弃用，建议 `httpx2`），当前零影响，可在 M1 收尾或依赖维护阶段统一评估，不阻塞波次 2。
3. **旧库真实迁移时机**：`WO-008A` 脚本已验收就绪，但真实旧 `比赛资料库/data` 迁移建议留待 M1 后端合拢完成并生成正式 `data/app.sqlite3` 后，先执行 `--dry-run` 预演再正式导入。
