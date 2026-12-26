# ANA-WO-001：哨音分类、分节统计与一键标漏哨后端实现

- **所属分支**：`feat/whistle-analytics`（严禁切到或提交到 `main`）
- **承接窗口**：Codex `ANA-01`
- **冻结契约**：详见 `docs/features/whistle-analytics/SPEC.md`
- **独占写边界**：
  - `backend/alembic/versions/0007_whistle_analytics.py`（新增）
  - `backend/app/db/models.py`
  - `backend/app/schemas/`（`analysis.py`、`media.py`、`review.py`、`stats.py` 及新增/扩展的 analytics schema）
  - `backend/app/api/`（`analysis.py`、`matches.py`、`media.py`、`reviews.py`、`reports.py`、`stats.py`）
  - `backend/app/services/`（`analysis_service.py`、`media_service.py`、`review_service.py`、`stats_service.py`、`report_service.py`、`training_export_service.py` 及可选新增 `analytics_service.py`）
  - `tests/test_whistle_analytics.py`（新增专项测试）
  - `docs/features/whistle-analytics/reports/ANA_WO_001_REPORT.md`（交付报告）
  - **严禁触碰**：`frontend/`、`docs/features/whistle-analytics/SPEC.md`、`docs/features/whistle-analytics/WINDOW_CHECKLIST.md` 及无关旧测试文件（若既有测试因新增字段需要同步断言，请在报告「遗留阻塞」列明，交由 `ANA-00` 统一处理）。

---

## 1. 业务目标

在 `feat/whistle-analytics` 分支落地哨音类型自动分辨（短哨/长哨/双哨/漏哨）、人工修正、整场/分节双模式节次统计、一键快捷标漏哨（`POST /api/media/{media_id}/no-call`）、单场鸣哨执裁数据面板接口（`GET /api/matches/{match_id}/whistle-analytics`）、跨场复盘库漏哨筛选、3090 训练集导出排除 `no_call` 与离线 HTML/PDF 简报升级。

---

## 2. 冻结契约与实现要求

### 2.1 Alembic 迁移 `0007` 与 ORM 模型
1. 新增 `backend/alembic/versions/0007_whistle_analytics.py`：
   - `revision = "0007"`，`down_revision = "0006"`（注意：现有 `0005_add_media_source_mode.py` 的 `revision` 为 `"0006"`，务必以 `"0006"` 为前置）。
   - `whistle_events` 表新增：
     - `whistle_type`: `sa.Text()`, `sa.CheckConstraint("whistle_type IN ('short','long','double','no_call')", name="ck_whistle_events_whistle_type")`, `nullable=False, server_default="short"`
     - `whistle_duration_sec`: `sa.Float(), nullable=True`
   - `media_files` 表新增：
     - `period_markers_json`: `sa.Text(), nullable=False, server_default="[]"`
   - `upgrade()` 中对已有 `whistle_events` 行做轻量安全回填：解析 `evidence_json`，提取 `whistle_duration_sec` 并按规则推导 `whistle_type`（异常 JSON 保持 `'short'`）。
   - `downgrade()` 正确回滚以上 3 列。
2. 同步更新 `backend/app/db/models.py` 中的 `MediaFile` 与 `WhistleEvent` 模型及表级约束。

### 2.2 双哨 / 长哨 / 短哨自动分类与人工修正
1. 实现纯函数 `classify_whistle_type(duration_sec: float | None, evidence: dict | None) -> tuple[str, float | None]`：
   - 若 `evidence` 中 `merged_whistles` 为长度 `>= 2` 的列表，或 `evidence.get("is_double_peak") is True` 或 `evidence.get("peak_count", 1) >= 2` -> `"double"`；
   - 否则若有效时长 `duration_sec is not None and duration_sec >= 0.60` -> `"long"`；
   - 否则 -> `"short"`。
   - 时长优先取传入的 `duration_sec`，若为空则从 `evidence.get("whistle_duration_sec")` 读取合法非负有限浮点数。
2. 在 `analysis_service.py` 中：
   - `execute_analysis` 与 `targeted_search` 在 `_merge_whistles` 之后写入 `WhistleEvent` 时，调用上述分类器自动填入 `whistle_type` 和 `whistle_duration_sec`；
   - `create_manual_event` 支持接收可选 `whistle_type`（默认 `"short"`）与 `whistle_duration_sec`；
   - `update_event`（`PATCH /api/whistle-events/{event_id}`）支持人工修正 `whistle_type` 与 `whistle_duration_sec`；
   - `event_output` 返回的 `WhistleEventOut` 必须包含 `whistle_type` 与 `whistle_duration_sec`。

### 2.3 素材节次分界点 `period_markers`
1. `backend/app/schemas/media.py`：
   - 定义 `PeriodLabel = Literal["Q1", "Q2", "Q3", "Q4", "OT"]` 与 `PeriodMarker(label: PeriodLabel, start_sec: Seconds)`；
   - `MediaFileOut` 增加 `period_markers: list[PeriodMarker] = Field(default_factory=list)`；
   - `MediaUpdateIn` 增加 `period_markers: list[PeriodMarker] | None = None`（校验 `label` 不可重复；`reject_null` 保持既有行为）。
2. `backend/app/services/media_service.py`：
   - `output(...)` 解析 `media.period_markers_json`（按 `start_sec` 升序）填充 `period_markers`；
   - `update_media(...)` 处理 `period_markers`：若 `media.duration_sec is not None` 且存在 `marker.start_sec > media.duration_sec` 则抛 `HTTPException(422, ...)`；按 `start_sec` 升序序列化写入 `media.period_markers_json`。

### 2.4 一键标漏哨 `POST /api/media/{media_id}/no-call`（`201`）
1. Schema：
   - `NoCallCreateIn`: `time_sec: Seconds`, `pre_roll_sec: Seconds = 10.0`, `post_roll_sec: Seconds = 4.0`, `title: str | None = None`（`extra="forbid"`）。
   - `NoCallCreateOut`: `event: WhistleEventOut`, `clip: ClipOut`, `review: ReviewOut`。
2. 业务逻辑：
   - 校验 `media` 存在且为有效音视频（含有效 `duration_sec`），且 `0 <= time_sec <= media.duration_sec`；
   - 计算 `start_sec = max(0.0, time_sec - pre_roll_sec)`，`end_sec = min(media.duration_sec, time_sec + post_roll_sec)`，确保 `start_sec < end_sec`（否则 422）；
   - 默认标题：若 `title` 为空或纯空白，则生成 `f"漏哨 {mm:02d}:{ss:02d}"`（`mm, ss = divmod(int(time_sec), 60)`）；
   - 创建 `WhistleEvent`（`source="manual"`, `whistle_type="no_call"`, `start_source="manual"`, `end_source="manual"`, `evidence_json='{"no_call": true}'`）；
   - 调用 `clip_service.create_clip` 生成对应切片（自动将事件置为 `clipped`）；
   - 调用 `review_service.save_review` 预置复盘记录：`review_status="unreviewed"`, `call_result="missed"`, `summary=默认标题或传入标题`；
   - 返回 `NoCallCreateOut(event=..., clip=..., review=...)`。

### 2.5 单场鸣哨与执裁统计 `GET /api/matches/{match_id}/whistle-analytics`
1. 节次归属函数 `resolve_period(media: MediaFile, time_sec: float) -> str`：
   - 若 `media.period_markers_json` 解析出非空列表（按 `start_sec` 升序）：取最后一个满足 `marker["start_sec"] <= time_sec` 的 `label`；若 `time_sec < markers[0]["start_sec"]` 返回 `"未分节"`；
   - 否则若 `media.period_label.strip().upper()` 在 `("Q1", "Q2", "Q3", "Q4", "OT")` 中，返回该规范化值；
   - 否则返回 `"未分节"`。
2. 聚合口径（见 `SPEC.md` 3.4）：
   - 自动排除 `WhistleEvent.status == "dismissed"`；
   - `total_whistles` = `short + long + double`（不含 `no_call`）；`no_call_count` = `whistle_type == "no_call"` 数量；
   - `by_period`：按 `["Q1", "Q2", "Q3", "Q4", "OT"]` 顺序输出有数据或已标分界的节次；若存在未分节事件则追加 `"未分节"`（若整场无任何事件，返回空列表 `[]`）；
   - `by_whistle_type`：`short`, `long`, `double` 数量及各自占比（`round(count / total_whistles, 4)`，`total_whistles == 0` 时全为 `0.0`）；
   - `by_call_result`：统计本场 `Clip` 的判罚结论分布 `{"correct", "missed", "incorrect", "discuss", "unset"}`；
   - `by_referee_position`：按本场 `MatchReferee` 角色（`CC`, `U1`, `U2`）统计本场各位置裁判吹哨/复盘片段数，并聚合未指派角色片段为 `"未指派"`；
   - `no_call_items`：按时间顺序返回所有未忽略的 `no_call` 事件（含 `event_id`, `clip_id`, `media_id`, `media_name`, `period`, `time_sec`, `title`, `summary`）。

### 2.6 跨场检索、概览统计、训练集导出保护与简报升级
1. `review_service.py` / `schemas/review.py` / `api/reviews.py` / `api/reports.py`：
   - `WhistleEventBrief` 新增 `whistle_type: WhistleType = "short"`；
   - `search_statement`、`GET /api/search/clips`、`GET /api/export/package`、`GET /api/export/report` 支持可选查询参数 `whistle_type: WhistleType | None = None`。
2. `stats_service.py` / `schemas/stats.py`：
   - `StatsOverviewOut` 新增 `no_call_clip_count: int = 0`（统计筛选范围内关联 `WhistleEvent.whistle_type == "no_call"` 的片段数）。
3. `training_export_service.py`：
   - `_collect_candidates` 严格跳过 `event.whistle_type == "no_call"` 的事件，绝不导出为正样本或难负样本。
4. `report_service.py`：
   - `match_report` 内嵌「本场鸣哨与分节统计」面板（总鸣哨数、短/长/双哨分布、分节统计表、裁判位置统计）及「漏哨（No-call）清单」；
   - `FILTER_LABELS` 增加 `"whistle_type": "哨音类型"`，并映射中文名称（短哨/长哨/双哨/漏哨）。

---

## 3. 测试与交付门槛

1. 新增隔离测试 `tests/test_whistle_analytics.py`（使用 `tmp_path`，严禁污染 `data/`），覆盖：
   - Alembic `0007` 升级/回滚与存量 `evidence_json` 回填；
   - 短哨（`<0.60s`）、长哨（`>=0.60s`）、双哨（`merged_whistles >= 2` / 双峰）自动分类与 `PATCH /api/whistle-events/{id}` 人工修正；
   - `PATCH /api/media/{id}` 保存/排序/校验 `period_markers`；
   - 整场 `period_markers` 与分节 `period_label` 两种模式下的 `GET /api/matches/{id}/whistle-analytics` 聚合精度（含排除 `dismissed`）；
   - `POST /api/media/{id}/no-call` 端到端创建事件 + 切片 + 预置 `missed` 复盘，及边界校验；
   - `GET /api/search/clips?whistle_type=no_call`、`GET /api/stats/overview` 的 `no_call_clip_count`；
   - `training_export_service.preview_whistle_dataset` / 导出逻辑严格排除 `whistle_type == "no_call"`；
   - `GET /api/matches/{id}/report` 生成的 HTML 包含分节鸣哨统计与漏哨清单。
2. 使用项目内 `.venv` 执行全量后端测试（`backend\.venv\Scripts\python.exe -m pytest`），确保零失败、零未预期跳过。
3. 将精简交付报告写入 `docs/features/whistle-analytics/reports/ANA_WO_001_REPORT.md`，并在回复末尾附「✅ 本窗口任务已完成 · 下一步指引」交接卡片。
