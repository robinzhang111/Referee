# Referee Review V2 — M1 统一接口契约（API CONTRACT）

> 本文件为前后端与并行工单之间的**唯一接口真值**。所有后端路由与前端 `src/api/` 必须严格遵守本契约中的路径、查询参数、字段名与枚举值。
> 所有接口统一前缀 `/api`，时间字段统一 UTC ISO-8601 字符串，错误响应统一 FastAPI `{"detail": "..."}`。

---

## 1. 通用枚举

- `match_format`: `"5v5" | "3v3"`
- `official_role`: `"CC" | "U1" | "U2"`（`3v3` 禁止 `U2`）
- `media_type`: `"video" | "audio" | "scoresheet" | "doc"`
- `run_type`: `"whistle" | "possession" | "full"`
- `run_status`: `"queued" | "running" | "completed" | "failed"`
- `event_source`: `"auto" | "manual"`
- `start_source`: `"ai_possession" | "fallback" | "manual"`
- `event_status`: `"pending" | "confirmed" | "clipped" | "dismissed"`
- `clip_status`: `"pending" | "ready" | "failed"`
- `review_status`: `"unreviewed" | "reviewed" | "flagged"`
- `call_result`: `"" | "correct" | "missed" | "incorrect" | "discuss"`

---

## 2. 系统与标签（WO-001）

- `GET /api/health`
  - Resp: `{"status": "ok", "db_ready": true, "version": "0.1.0"}`
- `POST /api/system/backup`
  - Body: `{"target_dir": "D:/backups/20261201"}`
  - Resp: `{"backup_db_path": "...", "integrity": "ok", "foreign_keys": "ok", "sha256": "..."}`
- `GET /api/tags`
  - Resp: `{"groups": [{"group_name": "犯规", "tags": [{"id": "...", "group_name": "犯规", "name": "拉人", "sort_order": 1, "is_builtin": true}]}]}`
- `POST /api/tags`
  - Body: `{"group_name": "自定义", "name": "关键回合"}` -> `201`
- `DELETE /api/tags/{tag_id}` -> `204`（内置标签返回 `400`）

---

## 3. 裁判员档案（WO-001）

- `GET /api/referees?q=`
  - Resp: `{"items": [{"id": "...", "name": "张三", "level": "国家级", "notes": "", "match_count": 3, "created_at": "..."}]}`
- `POST /api/referees` -> Body `{"name": "...", "level": "", "notes": ""}` -> `201`（重名 `409`）
- `PATCH /api/referees/{referee_id}` -> `200`
- `DELETE /api/referees/{referee_id}` -> `204`（已关联比赛 `409`）

---

## 4. 比赛管理（WO-001）

- `POST /api/matches`
  - Body:
    ```json
    {
      "match_format": "5v5",
      "match_date": "2026-11-20",
      "match_time": "19:30",
      "event_name": "市级联赛",
      "group_name": "男子甲组",
      "game_number": "G12",
      "home_team": "红队",
      "away_team": "蓝队",
      "score": "78:72",
      "winner": "红队",
      "foul_counts": "18:21",
      "tdu_notes": "",
      "special_incidents": "",
      "notes": "",
      "officials": {"CC": "张三", "U1": "李四", "U2": "王五"}
    }
    ```
- `GET /api/matches?q=&match_format=&match_date=&referee_id=`
  - Resp: `{"items": [MatchSummary], "total": 12}`
  - `MatchSummary` 含上述字段 + `id`, `officials`（`{"CC": {"referee_id": "...", "name": "张三"}, ...}`）, `media_count`, `clip_count`, `reviewed_clip_count`, `created_at`, `updated_at`。
- `GET /api/matches/{match_id}` -> `MatchSummary`
- `PATCH /api/matches/{match_id}` -> 部分更新，返回 `MatchSummary`
- `DELETE /api/matches/{match_id}` -> `204`

---

## 5. 素材管理与媒体流（WO-002B 挂载 WO-002A）

- `GET /api/matches/{match_id}/media`
  - Resp: `{"items": [MediaFileOut]}`
  - `MediaFileOut`: `id, match_id, media_type, original_name, display_name, file_size, sha256, duration_sec, fps, width, height, has_audio, has_waveform, camera_label, period_label, notes, imported_at, stream_url, download_url, waveform_url`
- `POST /api/matches/{match_id}/media/upload` (`multipart/form-data`: `file`, `media_type` 可选, `camera_label`, `period_label`, `notes`)
  - 同场同 SHA-256 返回 `200` + `{"duplicate": true, "media": MediaFileOut}`；新入库返回 `201` + `{"duplicate": false, "media": MediaFileOut}`。
  - `media_type="scoresheet"` 时自动替换本场旧记录表。
- `PATCH /api/media/{media_id}` -> 更新 `display_name / camera_label / period_label / notes`
- `DELETE /api/media/{media_id}` -> `204`
- `GET /api/media/{media_id}/stream` -> 支持 HTTP `Range` 字节流播放
- `GET /api/media/{media_id}/download` -> `Content-Disposition: attachment`
- `GET /api/media/{media_id}/waveform`
  - Resp: `{"media_id": "...", "duration_sec": 620.5, "sample_interval_sec": 0.1, "peaks": [0.02, 0.14, ...]}`

---

## 6. 检测任务与哨声/起点事件（WO-003B 挂载 WO-003A）

- `GET /api/detectors`
  - Resp: `{"whistle": [DetectorInfo], "possession": [DetectorInfo]}`
- `POST /api/media/{media_id}/analysis-runs`
  - Body: `{"run_type": "full", "whistle_detector": "baseline_narrowband", "possession_detector": "fallback_window", "params": {"pre_roll_sec": 12.0, "post_roll_sec": 3.0}}`
  - Resp (`202`): `AnalysisRunOut`（含 `id, media_id, run_type, detector_name, detector_version, status, progress, error_message, created_at, started_at, finished_at`）
- `GET /api/media/{media_id}/analysis-runs` -> `{"items": [AnalysisRunOut]}`
- `GET /api/analysis-runs/{run_id}` -> `AnalysisRunOut`
- `GET /api/analysis-runs/{run_id}/events-stream` -> `text/event-stream` (SSE)，推送 `{"status": "...", "progress": 0.45, "message": "...", "events_count": 12}`
- `GET /api/media/{media_id}/whistle-events?run_id=&status=`
  - Resp: `{"items": [WhistleEventOut]}`
  - `WhistleEventOut`: `id, run_id, media_id, source, whistle_time_sec, confidence, suggested_start_sec, start_source, suggested_end_sec, end_offset_sec, status, evidence, clip_id, created_at`
- `POST /api/media/{media_id}/whistle-events`（人工标哨）
  - Body: `{"whistle_time_sec": 125.4, "suggested_start_sec": 113.4, "suggested_end_sec": 128.4, "end_offset_sec": 3.0}` -> `201`
- `PATCH /api/whistle-events/{event_id}`（人工微调起止时间或标记 `confirmed / dismissed`）
  - Body: `{"suggested_start_sec": 115.0, "suggested_end_sec": 128.4, "status": "confirmed"}` -> `200`

---

## 7. 片段生成与管理（WO-003B）

- `POST /api/clips`（单条生成：来自哨声事件或纯手动区间）
  - Body: `{"match_id": "...", "media_id": "...", "whistle_event_id": null, "title": "Q2 掩护犯规", "start_sec": 115.0, "end_sec": 128.4}` -> `201` `ClipOut`
- `POST /api/clips/batch`（按勾选/已确认的哨声事件一键批量生成）
  - Body: `{"media_id": "...", "event_ids": ["...", "..."], "skip_existing": true}` -> `202` `{"job_id": "...", "queued_count": 8}`
- `GET /api/matches/{match_id}/clips` -> `{"items": [ClipWithReviewOut]}`
- `GET /api/clips/{clip_id}` -> `ClipWithReviewOut`
- `DELETE /api/clips/{clip_id}` -> `204`
- `GET /api/clips/{clip_id}/stream` -> HTTP `Range` 播放片段
- `GET /api/clips/{clip_id}/thumbnail` -> JPEG 缩略图

---

## 8. 复盘记录、跨场检索与导出（WO-004）

- `GET /api/clips/{clip_id}/review` -> `ReviewOut`（含 `id, clip_id, review_status, call_result, whistle_referee_id, whistle_referee_name, summary, notes, tag_ids, tags, revision_count, updated_at`）
- `PUT /api/clips/{clip_id}/review`
  - Body: `{"review_status": "reviewed", "call_result": "correct", "whistle_referee_id": null, "summary": "拉人判罚准确", "notes": "...", "tag_ids": ["..."]}`
  - 每次保存自动在 `review_revisions` 追加一条版本快照，返回 `ReviewOut`
- `GET /api/clips/{clip_id}/review/revisions` -> `{"items": [{"version": 1, "snapshot": {...}, "created_at": "..."}]}`
- `GET /api/search/clips?q=&match_id=&referee_id=&tag_id=&group_name=&review_status=&call_result=&start_source=&page=1&page_size=20`
  - Resp: `{"items": [ClipSearchItem], "total": 42, "page": 1, "page_size": 20}`
  - `ClipSearchItem` 含 `clip`、`match_brief`（日期/赛事/对阵）、`whistle_event_brief`（哨声时间/起点来源）、`review`（状态/结论/标签/摘要）
- `GET /api/export/reviews?format=json|csv&match_id=&tag_id=&review_status=`
  - 返回可下载的 JSON 或 UTF-8 BOM CSV 文件（含比赛、片段起止、标签、复盘结论与笔记）
