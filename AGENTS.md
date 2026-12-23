# Referee Review V2 — 工程与协作约定

> 唯一开发根目录：`D:\My_project\裁判员数据库\referee-review-v2`
> 历史旧版目录已清理归档，所有开发统一在本仓库 Git 分支体系内进行。

## 1. 角色分工（Gemini / Antigravity + Codex）

- **Gemini（Antigravity）**：按 `docs/WINDOW_CHECKLIST.md` 分窗口承担总控调度（`00`）与各阶段验收（`01~04`），维护 `docs/MASTER_PLAN.md`、`docs/ROADMAP.md` 与 `docs/work-orders/WO-xxx.md`。
- **Codex（实施窗口）**：按 `docs/WINDOW_CHECKLIST.md` 的纯数字阶段窗口（`01~08`，一个阶段一个窗口，不再使用 `02A/02B` 类字母拆分窗口），承接所属阶段的工单并输出轻量交付报告 `docs/reports/WO_*_REPORT.md`。

## 2. 技术栈与核心原则

- **单进程 / 单端口 / 单库**：FastAPI + SQLAlchemy 2.x + Alembic + 单一 SQLite（`data/app.sqlite3`）+ React/Vite/TypeScript + FFmpeg。
- **Python 版本要求**：使用项目内独立 `.venv`（Python >= 3.11），**禁止**使用系统 PATH 里的旧 `Python 3.8.15`（`D:\Study\Embedded\Yolo\python.exe`）。
- **数据库兼容未来扩展**：所有持久化通过 SQLAlchemy ORM / Repository 层访问，表结构变更必须通过 Alembic 迁移管理；不写锁死 CRUD 的 `BEFORE DELETE` 触发器，编辑历史通过 `review_revisions` 表留痕。
- **数据诚实与可追溯**：
  - 严禁覆盖原始录像/录音/记录表文件。
  - 严格区分 `start_source`：`ai_possession`（AI 识别进攻起点）、`fallback`（兜底前滚窗口）、`manual`（人工微调/手选），绝不把兜底窗口伪装成 AI 识别结果。
  - 不同检测模型的产出通过 `analysis_runs` 隔离共存，不互相覆盖。
- **代码简洁与可读性**：不引入过度抽象，不把业务拆散成多进程或多虚拟环境；仅重型/冲突的 AI 推理插件未来才按需隔离。

## 3. 工单实施与交付门槛

1. **严格按工单范围实施**：不顺手修改范围外模块，不提前私自开发后续工单功能。
2. **契约一致**：工单中约定的表名、字段名、枚举值、API 路径与响应结构不得私自改名；确有必要调整时在回复中明确说明原因。
3. **测试隔离**：所有自动化测试必须使用 `tmp_path` 隔离数据库与文件目录，不得污染项目 `data/` 目录。
4. **交付前自检必跑**：后端必须通过 `pytest`（零失败、零未预期跳过）；前端工单必须通过 `tsc --noEmit` 与 `vite build`。
5. **交付报告与自动交接卡片**：Codex 完成后将精简交付报告写入 `docs/reports/WO_XXX_REPORT.md`（特性分支则写入 `docs/features/<feature>/reports/`，仅含：① 改动/新增文件列表；② 实际执行的 Python/命令与测试结果；③ 与工单的差异或已知边界；④ 遗留阻塞项），并在回复末尾输出「✅ 本窗口任务已完成 · 下一步指引」交接卡片。无需手写全量 SHA-256 清单。

## 4. 多特性分支分级分治协作规范（v2.0+ 启用）

自 `v2.0.0`（`main` 基线）起，所有新大功能采用 **「主线总控 → 特性分支总控 → 特性子实施窗口」** 三级分治，详见 `docs/FEATURE_BRANCH_GUIDE.md`：

1. **分支隔离**：`main` 永远保持稳定可发布状态；每个新大功能独立切出 `feat/<feature-slug>` 分支，所有开发、测试与验收都在特性分支内闭环后再合入 `main`。
2. **目录与文档防冲突**：每个特性在 `docs/features/<feature-slug>/` 下独立维护 `SPEC.md`、`WINDOW_CHECKLIST.md`、`work-orders/` 与 `reports/`，严禁多个并行特性互相修改彼此的特性目录或抢占全局 `WO-xxx` 编号。
3. **本地环境共享 + 独占文件边界**：同一特性分支下的多个子实施窗口共享本机 `.venv` 与 `node_modules`，由该特性的总控窗口（`<PREFIX>-00`）划定互不重叠的独占写边界，确保零文件踩踏。
4. **收尾归档**：特性分支验收合并回 `main` 后，可按需归档或关闭该特性对应的所有旧聊天窗口，保持侧边栏清爽。
