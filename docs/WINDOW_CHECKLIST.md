# 独立窗口阶段清单（Gemini + Codex 双侧协作表）

> 本清单与 `docs/MASTER_PLAN.md`、`docs/API_CONTRACT.md`、`docs/ROADMAP.md` 严格对齐。
> **窗口命名铁律**：**一个阶段 = 一个纯数字独立窗口（`01`、`02`……）**，不再使用 `02A/02B`、`05B`、`06A` 等字母拆分窗口；同一阶段的连续任务与补验均在原窗口内接续完成。
> 项目根目录：`D:\My_project\裁判员数据库\referee-review-v2`（旧目录 `比赛资料库` 与 `哨声检测` 只读留档，禁止修改）。

---

## 一、Gemini（Antigravity）独立窗口清单（5 个）

| 窗口命名 | 所属阶段 | 核心职责 | 核心产出 |
| :--- | :--- | :--- | :--- |
| `00 \| 项目总控与工单调度` | 全程 | 维护总规划、接口契约与路线图、签发 `docs/work-orders/WO-*.md`、阶段 Go/No-Go 决策 | `docs/MASTER_PLAN.md`, `docs/API_CONTRACT.md`, `docs/work-orders/WO-*.md` |
| `01 \| 第1波次基础模块验收` | M1 波次 1 | 集中验收基础模块（数据库/媒体引擎/检测协议/前端/旧库迁移脚本），核对契约一致性并放行合拢 | `docs/reports/ACCEPT_WAVE1.md` |
| `02 \| 后端合拢与复盘检索验收` | M1 波次 2 | 验收素材上传、检测队列 SSE、自动截片、复盘留痕、跨场检索、导出与 `start.cmd` | `docs/reports/ACCEPT_WAVE2.md` |
| `03 \| 前后端联调与M1整体验收` | M1 收尾 | 验收真实前后端联调、快捷键体验与一键启动，陪你用真实篮球录像完成 M1 端到端试用并冻结 M1 | `docs/reports/ACCEPT_M1.md` |
| `04 \| 性价比模型选型与M2验收` | M2 | 协同评估高性价比篮球哨声/进攻起点模型，验收 M2 全部模型插件与统计看板 | `docs/reports/ACCEPT_M2.md` |

---

## 二、Codex（本机）独立窗口清单（8 个纯数字阶段窗口）

> 每个阶段只维护 **1 个**纯数字编号 Codex 窗口；同一阶段的连续工单直接在该窗口内接续。每完成一张工单输出轻量交付报告 `docs/reports/WO_*_REPORT.md`。

| 窗口命名 | 所属阶段 | 承接工单与核心任务 | 交付报告 |
| :--- | :--- | :--- | :--- |
| `01 \| 项目骨架与统一数据库API` | M1 | 独立 `.venv`、统一 11 表迁移、18+11 标签 Seed、比赛/裁判/标签/在线备份 API（`WO-001`） | `docs/reports/WO_001_REPORT.md` |
| `02 \| 后端媒体检测与复盘合拢` | M1 | FFmpeg 媒体引擎（`WO-002A`）→ 素材上传/波形/Range API（`WO-002B`）→ 检测队列/SSE/截片 API（`WO-003B`）→ 复盘留痕/跨场检索/导出与 `start.cmd`（`WO-004`） | `WO_002A / 002B / 003B / 004_REPORT.md` |
| `03 \| 可插拔检测器协议与基线` | M1 | `WhistleDetector`/`PossessionStartDetector` 协议、注册表、窄带哨声基线、兜底窗口降级、子进程适配器（`WO-003A`） | `docs/reports/WO_003A_REPORT.md` |
| `04 \| 保留（已并入窗口02收口）` | M1 | 原独立复盘 API 已由窗口 `02` 连续收口；后续若需独立后端专项回归再启用 | — |
| `05 \| React前端工作台` | M1 | 完整 React/Vite/TS 工作台、Canvas 波形时间轴截片台、高频复盘快捷键与波次 2 联调打磨（`WO-005` → `WO-005B`） | `WO_005 / 005B_REPORT.md` |
| `06 \| 高性价比哨声模型与评测` | M2 | 哨声多模型横评基准（`WO-006A`）→ 双模型 ONNX 插件（`WO-006`）→ 实验室 3090 导出与篮球微调工具包（`WO-009`） | `WO_006A / 006 / 009_REPORT.md` |
| `07 \| 进攻起点视频识别插件` | M2 | 轻量视频运动切分起点 + ONNX 球/人控球链插件底座，证据不足平滑降级 `fallback`（`WO-007`） | `docs/reports/WO_007_REPORT.md` |
| `08 \| 旧库迁移与裁判统计看板` | M2 | 旧 `比赛资料库` 一次性只读迁移（`WO-008A`）→ 执裁与判罚统计看板前后端（`WO-008`） | `WO_008A / 008_REPORT.md` |

---

## 三、新窗口标准开场白

### 新开 Gemini（Antigravity）窗口
```text
请先阅读 D:\My_project\裁判员数据库\referee-review-v2\docs\MASTER_PLAN.md 和 D:\My_project\裁判员数据库\referee-review-v2\docs\WINDOW_CHECKLIST.md。
本窗口负责【粘贴窗口名】，本次需要处理/验收的输入文件是：<填入路径>。
```

### 新开 Codex 窗口
```text
请先阅读 D:\My_project\裁判员数据库\referee-review-v2\AGENTS.md、docs\API_CONTRACT.md 和 docs\WINDOW_CHECKLIST.md，并严格按照 D:\My_project\裁判员数据库\referee-review-v2\docs\work-orders\WO-XXX.md 的契约在 D:\My_project\裁判员数据库\referee-review-v2 完成代码实现、自动化测试与轻量交付报告 docs/reports/WO_XXX_REPORT.md。
```

---

## 四、窗口任务完成时的自动交接规则（Gemini 与 Codex 通用）

每当一个独立窗口的本阶段任务**完成（或到达交接节点）**时，必须在回复末尾自动输出醒目的交接卡片，明确告知用户“本窗口已完成、现在整体进度到哪、下一步该切换哪个对话框、以及直接可复制的下一步指令”：

```markdown
---
### ✅ 本窗口任务已完成 · 下一步指引
- **当前总进度**：M1 / M2 阶段名称（简述已完成项与待办项）
- **下一步切换窗口**：`[Gemini / Codex] XX | 窗口名`
- **下一步操作**：一句话说明去那个窗口做什么（如涉及新窗口，直接附可复制的开场白/指令）
```
