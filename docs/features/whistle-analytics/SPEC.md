# 哨音类型分析、分节鸣哨统计与快捷标漏哨（SPEC）

- **所属分支**：`feat/whistle-analytics`（基于 `main` 独立开发，验收通过后优先合入 `main` 发 `v2.1.0`）
- **特性总控窗口**：`[Gemini] ANA-00 | 哨音分析与分节统计总控`
- **需求来源**：真实裁判老师试用反馈（每节几声哨、双哨/长哨/短哨分辨、单场数据统计、漏哨 No-call 复盘）

---

## 1. 三大核心能力

### 1.1 双哨 / 长哨 / 短哨自动分辨 + 人工修正
- **分类标准**：
  - `double`（**双哨**）：同回合连哨/补哨合并数量 `>= 2` 声（`evidence["merged_whistles"]`），或单段内检出明显双峰停顿再响；
  - `long`（**长哨**）：单声哨持续时长 **`>= 0.60s`**；
  - `short`（**短哨**）：单声哨持续时长 **`< 0.60s`**；
  - `no_call`（**漏哨**）：人工快捷标记的裁判该吹未吹回合。
- **持久化与接口**：
  - Alembic `0007`：在 `whistle_events` 表新增 `whistle_type`（枚举 `short | long | double | no_call`，默认按历史数据/时长推断或 `short`）与 `whistle_duration_sec`（浮点可空）；
  - `PATCH /api/whistle-events/{id}` 支持人工修正 `whistle_type`；
  - 严格约束：`training_export_service` 导出 3090 哨声微调包时，自动排除 `whistle_type == "no_call"`，防止污染哨声音频训练集。

### 1.2 每节鸣哨统计（Q1–Q4/OT）+ 单场执裁数据面板 + 赛后简报升级
- **分节双模式兼容**：
  - 分节上传素材：直接读取 `media_files.period_label`（`Q1 / Q2 / Q3 / Q4 / OT`）归类；
  - 整场单个视频：Alembic `0007` 在 `media_files` 表新增 `period_markers_json`（JSON 数组，如 `[{"label":"Q1","start_sec":12.5},{"label":"Q2","start_sec":910.0}]`），支持 `PATCH /api/media/{id}` 保存节次分界点；工作台提供一键 **「标记 Q1 / Q2 / Q3 / Q4 / OT 开始」** 按钮，落点后即时刷新每节统计。
- **单场数据统计接口与展示**：
  - 新增 `GET /api/matches/{match_id}/whistle-analytics`：返回 `total_whistles`、`by_period`（每节总数与短/长/双哨分布）、`by_whistle_type`（短/长/双哨数量与占比）、`no_call_count`、`by_call_result`、`by_referee_position`；
  - 比赛详情页新增「本场鸣哨与执裁数据」可视化卡片（每节柱状图 + 哨音类型占比 + 漏哨统计）；
  - `report_service.py` 生成的离线可打印 HTML/PDF 简报同步内嵌上述统计表与漏哨清单。

### 1.3 一键快捷标记「漏哨（No-call）」闭环
- 工作台播放器下方提供 **「标记漏哨（快捷键 `N`）」** 按钮：
  - 按当前播放时间 $t$ 切出 `[max(0, t-10), min(duration, t+4)]` 片段；
  - 自动创建 `whistle_type = "no_call"` 事件 + 对应切片，并将该片段复盘记录预置为 `call_result = "missed"`、标题 `漏哨 mm:ss`；
- 跨场复盘库快捷筛选芯片新增 **「漏哨」**，单场数据面板与赛后简报单独展示漏哨清单。
