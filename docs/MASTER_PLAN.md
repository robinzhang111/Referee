# 裁判员哨声自动截片与复盘系统 V2 总体规划（MASTER PLAN）

> 唯一开发根目录：`D:\My_project\裁判员数据库\referee-review-v2`
> 历史只读留档：`D:\My_project\裁判员数据库\比赛资料库`、`D:\My_project\裁判员数据库\哨声检测`
> 配套窗口表：[WINDOW_CHECKLIST.md](WINDOW_CHECKLIST.md) · 进度总表：[ROADMAP.md](ROADMAP.md)

---

## 1. 重构背景与核心目标

旧项目在迭代过程中积累了 4 个 Python 虚拟环境、双端口服务 + iframe 拼接、两套互不兼容的 SQLite（`library.sqlite3` + `workbench.sqlite3`）以及散落 JSON 任务文件。V2 采用**旁路全新目录干净重建**，围绕以下核心目标推进：

1. **M1 主目标**：打通单机真实篮球录像的「**比赛与录像建档 → 哨声触发自动截片 → 分类复盘 → 跨场检索**」日常可用闭环（RK3588 与 Windows EXE 打包暂缓）。
2. **渐进自动截片**：优先采用视频识别的进攻起点、终点默认哨后 3 秒（可调）；起点 `unknown` 或暂未接入视频模型时自动提供可微调兜底窗口（默认哨前 12 秒 ~ 哨后 3 秒），并显式记录 `start_source`（`ai_possession` / `fallback` / `manual`），支持快速单条确认与一键批量生成。
3. **AI 模型可插拔**：定义 `WhistleDetector` 与 `PossessionStartDetector` 统一接口，通过 `analysis_runs` 隔离多模型产出。M1 先用轻量基线与手动标哨跑通端到端链路，待确认高性价比音频/视频模型后在 M2 无缝热插拔接入并支持同片对比。
4. **统一数据库与单机架构**：收敛为**单进程、单端口、单一 SQLite**（FastAPI + SQLAlchemy 2.x + Alembic + React/Vite/TS + FFmpeg），未来若升级团队多人版仅需切换 `DATABASE_URL` 至 PostgreSQL。

---

## 2. 统一数据库核心模型（11 张表）

主库 `data/app.sqlite3`（开启 `PRAGMA foreign_keys = ON` 与 WAL 模式），覆盖 6 大核心域 + 预留裁判员实体：

- **比赛与裁判员域**：`matches`（5v5/3v3、日期/对阵/比分/犯规/TDU/特殊情况）、`referees`（独立裁判档案）、`match_referees`（`CC/U1/U2` 执裁关联，3v3 拒绝 U2）。
- **素材域**：`media_files`（视频/音频/记录表/文档，含 `sha256` 同场去重、时长/fps/分辨率、波形峰值路径）。
- **检测与事件域**：`analysis_runs`（模型名/版本/参数/进度/状态）、`whistle_events`（自动或手动哨声时间、置信度、建议起止、`start_source`、依据 JSON）。
- **片段域**：`clips`（归属 `match_id` + `media_id` + 可空 `whistle_event_id`，起止秒数、文件与缩略图路径）。
- **复盘与标签域**：`reviews`（复盘状态、判罚结论、吹哨责任裁判、笔记）、`tags`（内置 18 项犯规 + 11 项违例 + 自定义扩展）、`clip_tags`（多对多标签关联）、`review_revisions`（编辑快照留痕，不锁死正常 CRUD）。

---

## 3. 里程碑与工单排期

### M1：单机端到端复盘闭环（WO-001 ~ WO-005）
1. **WO-001**：后端项目骨架、统一 11 表 SQLAlchemy + Alembic 迁移、18+11 标签 Seed、比赛/裁判/标签/在线备份恢复 API 与 `pytest`。
2. **WO-002**：多视频流式上传与 SHA-256 去重命名、单张记录表自动替换、FFmpeg 探针、音频波形峰值提取、HTTP Range 播放与整场文件清理。
3. **WO-003**：`WhistleDetector` / `PossessionStartDetector` 抽象协议、轻量基线检测器 + 手动标哨、兜底窗口、进程内异步队列 + SSE 实时进度、单条/批量 FFmpeg 精确截片与缩略图。
4. **WO-004**：复盘记录与 `review_revisions` 留痕、跨比赛多维筛选检索 API（比赛/裁判/标签/状态/关键词）、JSON/CSV 导出。
5. **WO-005**：React/Vite/TS 前端工作台（比赛管理、波形时间轴截片台、复盘检索页）与 Windows `start.cmd` 一键启动。

### M2：高性价比模型接入与数据深化（WO-006 ~ WO-008，按需开启）
> **算力分工（本地 CPU + 实验室 RTX 3090）**：模型权重导出与篮球域微调（如针对球鞋摩擦/场馆回声/蜂鸣器的难负样本微调）统一在**实验室 Linux RTX 3090** 执行；回传轻量 `.onnx` + `.meta.json` 至本机 `referee-review-v2/models/`，本机 Windows 仅运行轻量 ONNX CPU 推理，零改动热替换。

6. **WO-006**：接入双模型 ONNX 哨声插件（`frame_mn10` + `CED-Tiny`）+ `prepare_whistle_onnx.py` 检查与 3090 导出指引，配合 `benchmark_whistle.py` 在真实篮球录像上实测择优；若零样本精度不足，后续追加 3090 篮球微调脚本并产出微调版 `.onnx`。
7. **WO-007**：接入轻量化进攻/控球起点视频模型插件（置信度不足平滑降级 `fallback`）。
8. **WO-008**：裁判员个人执裁与错漏判统计看板 + 旧 `比赛资料库/data` 一次性导入脚本。

---

## 4. 协作与验收闭环

- **Gemini（Antigravity）**：按 [WINDOW_CHECKLIST.md](WINDOW_CHECKLIST.md) 划分 5 个职责清晰的窗口，负责总控签发工单、阶段代码/测试验收与进度更新。
- **Codex**：按 1 窗口 = 1 工单开展实施，交付代码、自动化测试与轻量报告 `docs/reports/WO_XXX_REPORT.md`。
- **通用交接规范**：任何窗口完成本阶段任务时，必须在末尾输出标准交接卡片（见 [WINDOW_CHECKLIST.md](WINDOW_CHECKLIST.md#四窗口任务完成时的自动交接规则gemini-与-codex-通用)）。
