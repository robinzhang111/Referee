import csv
from datetime import datetime, timedelta, timezone
import importlib
import io
import json
import os
from pathlib import Path
import subprocess

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Clip, ClipTag, Match, MatchReferee, MediaFile, Referee, Review, ReviewRevision, Tag, WhistleEvent


REVIEW_FIELDS = {"id", "clip_id", "review_status", "call_result", "whistle_referee_id",
                 "whistle_referee_name", "summary", "notes", "tag_ids", "tags", "revision_count", "updated_at"}
CLIP_FIELDS = {"id", "match_id", "media_id", "whistle_event_id", "title", "start_sec", "end_sec",
               "status", "created_at", "stream_url", "thumbnail_url", "filename", "download_url"}
SNAPSHOT_FIELDS = {"review_status", "call_result", "whistle_referee_id", "summary", "notes", "tag_ids", "tag_names"}


@pytest.fixture
def graph(db_session):
    db = db_session
    refs = [Referee(name=name) for name in ("甲裁判", "乙裁判", "责任裁判")]
    matches = [Match(match_date=f"2026-11-{20 + i}", event_name=event,
                     home_team=home, away_team=away)
               for i, (event, home, away) in enumerate((
                   ("市级联赛", "红队", "蓝队"), ("校园杯", "绿队", "白队"),
               ))]
    tags = [Tag(group_name=group, name=name, sort_order=i)
            for i, (group, name) in enumerate((("犯规", "测试拉人"), ("犯规", "测试推人"),
                                             ("违例", "测试走步"), ("自定义", "关键回合")))]
    db.add_all([*refs, *matches, *tags])
    db.flush()
    # 同一裁判占两个角色也不能增加检索行数。
    db.add_all([MatchReferee(match_id=matches[0].id, referee_id=refs[0].id, role=role)
                for role in ("CC", "U1")])
    db.add(MatchReferee(match_id=matches[1].id, referee_id=refs[1].id, role="CC"))
    media = [MediaFile(match_id=match.id, media_type="video", original_name="原始.mp4",
                       display_name="主机位", relative_path=f"matches/{match.id}/original.mp4",
                       file_size=100, sha256=str(i) * 64, duration_sec=200, has_audio=True)
             for i, match in enumerate(matches)]
    db.add_all(media)
    db.flush()
    clips = []
    events = []
    for i, source in enumerate(("fallback", "ai_possession", "manual", None, None, "ai_possession")):
        match_index = 0 if i < 3 else 1
        event = None
        if source:
            event = WhistleEvent(media_id=media[match_index].id,
                                 source="manual" if source == "manual" else "auto",
                                 whistle_time_sec=22, suggested_start_sec=10, start_source=source,
                                 suggested_end_sec=25, status="clipped")
            db.add(event)
            db.flush()
        events.append(event)
        clips.append(Clip(match_id=matches[match_index].id, media_id=media[match_index].id,
                          whistle_event_id=event.id if event else None, start_sec=10, end_sec=25,
                          title=f"片段{i}" + (" 100%_命中" if i == 3 else ""), status="ready",
                          created_at=datetime(2026, 12, 1, tzinfo=timezone.utc) + timedelta(seconds=i)))
    db.add_all(clips)
    db.commit()
    return {"refs": refs, "matches": matches, "tags": tags, "clips": clips, "events": events}


def save(client, clip, **fields):
    payload = {"review_status": "reviewed", "call_result": "correct", "whistle_referee_id": None,
               "summary": "", "notes": "", "tag_ids": [], **fields}
    response = client.put(f"/api/clips/{clip.id}/review", json=payload)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def reviewed_graph(client, graph):
    clips, refs, tags = graph["clips"], graph["refs"], graph["tags"]
    save(client, clips[0], whistle_referee_id=refs[2].id, summary="拉人准确",
         notes='位置合理, 视角"清楚"\n保持观察', tag_ids=[tags[i].id for i in (0, 1, 3)])
    save(client, clips[1], review_status="flagged", call_result="discuss", whistle_referee_id=refs[0].id,
         summary="疑难判罚", tag_ids=[tags[i].id for i in (0, 2)])
    save(client, clips[2], call_result="incorrect", tag_ids=[tags[2].id])
    save(client, clips[4], review_status="unreviewed", call_result="", tag_ids=[tags[3].id])
    save(client, clips[5], call_result="missed", whistle_referee_id=refs[0].id)
    return graph


def search(client, **filters):
    response = client.get("/api/search/clips", params=filters)
    assert response.status_code == 200, response.text
    return response.json()


def test_empty_search_contract(client):
    response = client.get("/api/search/clips")
    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "page": 1, "page_size": 20}


def test_default_review_does_not_create_rows(client, db_session, graph):
    clip = graph["clips"][3]
    path = f"/api/clips/{clip.id}/review"
    response = client.get(path)
    assert response.status_code == 200
    review = response.json()
    assert set(review) == REVIEW_FIELDS
    assert review == {"id": "", "clip_id": clip.id, "review_status": "unreviewed", "call_result": "",
                      "whistle_referee_id": None, "whistle_referee_name": None, "summary": "", "notes": "",
                      "tag_ids": [], "tags": [], "revision_count": 0, "updated_at": review["updated_at"]}
    assert datetime.fromisoformat(review["updated_at"]).utcoffset().total_seconds() == 0
    assert client.get(path + "/revisions").json() == {"items": []}
    assert db_session.scalar(select(func.count()).select_from(Review)) == 0
    assert client.get(f"/api/clips/{clip.id}").json()["review"] is None
    assert all(item["review"] is None for item in search(client)["items"])


@pytest.mark.parametrize("method,suffix", [("get", ""), ("put", ""), ("get", "/revisions")])
def test_missing_clip_review_is_404(client, method, suffix):
    response = getattr(client, method)("/api/clips/missing/review" + suffix,
                                       **({"json": {}} if method == "put" else {}))
    assert response.status_code == 404
    assert isinstance(response.json()["detail"], str)


def test_review_versions_tag_replacement_and_clip_match_integration(client, db_session, graph):
    clip, tags, ref = graph["clips"][0], graph["tags"], graph["refs"][2]
    first = save(client, clip, whistle_referee_id=ref.id, summary="第一版", notes="原始笔记",
                 tag_ids=[tags[0].id, tags[1].id, tags[0].id])
    second = save(client, clip, review_status="flagged", call_result="discuss", summary="第二版",
                  notes="修改笔记", tag_ids=[tags[3].id])
    third = save(client, clip, review_status="flagged", call_result="discuss", summary="第二版",
                 notes="修改笔记", tag_ids=[tags[3].id])
    assert set(first) == REVIEW_FIELDS
    assert first["id"] == second["id"] == third["id"]
    assert [item["revision_count"] for item in (first, second, third)] == [1, 2, 3]
    assert first["whistle_referee_name"] == ref.name
    assert second["whistle_referee_name"] is None
    assert len(first["tag_ids"]) == 2
    assert set(first["tag_ids"]) == {tags[0].id, tags[1].id}
    assert second["tag_ids"] == [tags[3].id]
    assert second["tags"] == [{"id": tags[3].id, "group_name": "自定义", "name": "关键回合",
                               "sort_order": 3, "is_builtin": False}]
    assert first["updated_at"] <= second["updated_at"] <= third["updated_at"]
    path = f"/api/clips/{clip.id}/review"
    assert client.get(path).json() == third
    revisions = client.get(path + "/revisions").json()["items"]
    assert [row["version"] for row in revisions] == [1, 2, 3]
    for row, saved in zip(revisions, (first, second, third)):
        assert set(row) == {"version", "snapshot", "created_at"}
        assert set(row["snapshot"]) == SNAPSHOT_FIELDS
        assert row["snapshot"] == {**{field: saved[field] for field in SNAPSHOT_FIELDS - {"tag_names"}},
                                   "tag_names": [tag["name"] for tag in saved["tags"]]}
        assert datetime.fromisoformat(row["created_at"]).utcoffset().total_seconds() == 0
    # 删除自定义标签后，历史快照仍保留当时名称与 ID。
    assert client.delete(f"/api/tags/{tags[3].id}").status_code == 204
    assert client.get(path).json()["tag_ids"] == []
    assert client.get(path + "/revisions").json()["items"] == revisions
    final = save(client, clip, summary="最终复盘")
    assert final["revision_count"] == 4
    detail = client.get(f"/api/clips/{clip.id}").json()
    assert set(detail) == CLIP_FIELDS | {"review"}
    assert detail["review"] == final
    listed = client.get(f"/api/matches/{clip.match_id}/clips").json()["items"]
    assert [item["review"] for item in listed] == [final, None, None]
    summary = client.get(f"/api/matches/{clip.match_id}").json()
    assert (summary["clip_count"], summary["reviewed_clip_count"]) == (3, 1)
    matches = client.get("/api/matches").json()["items"]
    assert next(item for item in matches if item["id"] == clip.match_id) == summary
    save(client, clip, review_status="flagged")
    assert client.get(f"/api/matches/{clip.match_id}").json()["reviewed_clip_count"] == 0
    assert db_session.scalar(select(func.count()).select_from(Review).where(Review.clip_id == clip.id)) == 1
    assert client.delete(f"/api/clips/{clip.id}").status_code == 204
    assert db_session.scalar(select(func.count()).select_from(ReviewRevision)) == 0
    assert db_session.scalar(select(func.count()).select_from(ClipTag)) == 0


@pytest.mark.parametrize("change", [
    {"whistle_referee_id": "missing"}, {"tag_ids": ["missing"]}, {"review_status": "invalid"},
    {"call_result": "invalid"}, {"summary": None}, {"notes": None}, {"tag_ids": None},
    {"tag_ids": [None]}, {"unknown": True},
])
def test_invalid_save_is_atomic(client, db_session, graph, change):
    clip = graph["clips"][0]
    before = save(client, clip, summary="保留", tag_ids=[graph["tags"][0].id])
    path = f"/api/clips/{clip.id}/review"
    payload = {"summary": "不应保存", "tag_ids": [graph["tags"][1].id, "missing"]} if "tag_ids" in change else {"summary": "不应保存"}
    response = client.put(path, json={**payload, **change})
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)
    assert client.get(path).json() == before
    assert db_session.scalar(select(func.count()).select_from(ReviewRevision)) == 1


def test_invalid_first_save_leaves_no_review(client, db_session, graph):
    response = client.put(f"/api/clips/{graph['clips'][0].id}/review",
                          json={"tag_ids": [graph["tags"][0].id, "missing"]})
    assert response.status_code == 422
    for model in (Review, ReviewRevision, ClipTag):
        assert db_session.scalar(select(func.count()).select_from(model)) == 0


@pytest.mark.parametrize("has_review", [False, True])
def test_revision_insert_failure_rolls_back_entire_save(client, db_session, graph, monkeypatch, has_review):
    clip = graph["clips"][0]
    path = f"/api/clips/{clip.id}/review"
    if has_review:
        save(client, clip, summary="已保存", tag_ids=[graph["tags"][0].id])
    before = client.get(path).json()
    original_flush = Session.flush

    def fail_revision(db, *args, **kwargs):
        if any(isinstance(row, ReviewRevision) for row in db.new):
            raise IntegrityError("revision insert", {}, Exception("injected failure"))
        return original_flush(db, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Session, "flush", fail_revision)
        response = client.put(path, json={"summary": "不应保存", "tag_ids": [graph["tags"][1].id]})
    assert response.status_code == 409
    assert client.get(path).json() == before
    for model in (Review, ReviewRevision, ClipTag):
        assert db_session.scalar(select(func.count()).select_from(model)) == int(has_review)


def test_search_frozen_fields_pagination_and_distinct_counts(client, reviewed_graph):
    graph = reviewed_graph
    result = search(client)
    assert set(result) == {"items", "total", "page", "page_size"}
    assert result["total"] == 6
    assert [item["clip"]["id"] for item in result["items"]] == [clip.id for clip in reversed(graph["clips"])]
    for item in result["items"]:
        assert set(item) == {"clip", "match_brief", "whistle_event_brief", "review"}
        assert set(item["clip"]) == CLIP_FIELDS
        assert set(item["match_brief"]) == {"id", "match_date", "event_name", "home_team", "away_team"}
        index = next(i for i, clip in enumerate(graph["clips"]) if clip.id == item["clip"]["id"])
        event = graph["events"][index]
        assert item["whistle_event_brief"] == ({"whistle_time_sec": 22, "start_source": event.start_source} if event else None)
        if index == 3:
            assert item["review"] is None
        else:
            assert set(item["review"]) == REVIEW_FIELDS
            assert item["review"] == client.get(f"/api/clips/{item['clip']['id']}/review").json()
    pages = [search(client, page=page, page_size=2) for page in range(1, 5)]
    assert all(row["total"] == 6 and row["page_size"] == 2 for row in pages)
    assert [row["page"] for row in pages] == [1, 2, 3, 4]
    assert [item for page in pages for item in page["items"]] == result["items"]
    assert search(client, group_name="犯规")["total"] == 2
    assert search(client, referee_id=graph["refs"][0].id)["total"] == 4


@pytest.mark.parametrize("filters,expected", [
    ({"q": "片段0"}, [0]), ({"q": "拉人准确"}, [0]), ({"q": "保持观察"}, [0]),
    ({"q": "市级"}, [0, 1, 2]), ({"q": "红队"}, [0, 1, 2]), ({"q": "蓝队"}, [0, 1, 2]),
    ({"q": "%"}, [3]), ({"q": "_"}, [3]), ({"q": "' OR 1=1 --"}, []),
    ({"match_id": "@match0"}, [0, 1, 2]), ({"match_id": "@match1"}, [3, 4, 5]),
    ({"referee_id": "@ref0"}, [0, 1, 2, 5]), ({"referee_id": "@ref1"}, [3, 4, 5]),
    ({"referee_id": "@ref2"}, [0]), ({"tag_id": "@tag0"}, [0, 1]),
    ({"group_name": "犯规"}, [0, 1]), ({"group_name": "违例"}, [1, 2]),
    ({"group_name": "自定义"}, [0, 4]), ({"group_name": "unclassified"}, [3, 5]),
    ({"review_status": "unreviewed"}, [3, 4]), ({"review_status": "reviewed"}, [0, 2, 5]),
    ({"review_status": "flagged"}, [1]), ({"call_result": "correct"}, [0]),
    ({"call_result": "discuss"}, [1]), ({"call_result": "incorrect"}, [2]), ({"call_result": "missed"}, [5]),
    ({"start_source": "fallback"}, [0]), ({"start_source": "ai_possession"}, [1, 5]),
    ({"start_source": "manual"}, [2, 3, 4]),
    ({"q": "位置合理", "match_id": "@match0", "referee_id": "@ref2", "tag_id": "@tag0",
      "group_name": "犯规", "review_status": "reviewed", "call_result": "correct", "start_source": "fallback"}, [0]),
    ({"tag_id": "@tag0", "review_status": "flagged", "start_source": "ai_possession"}, [1]),
    ({"referee_id": "@ref0", "match_id": "@match1", "call_result": "missed"}, [5]),
    ({"group_name": "unclassified", "review_status": "unreviewed", "start_source": "manual"}, [3]),
    ({"tag_id": "@tag0", "group_name": "unclassified"}, []),
    ({"tag_id": "@tag0", "group_name": "违例"}, [1]),
    ({"match_id": "missing"}, []), ({"referee_id": "missing"}, []), ({"tag_id": "missing"}, []),
    ({"group_name": "missing"}, []),
])
def test_search_filters_and_intersections(client, reviewed_graph, filters, expected):
    graph = reviewed_graph
    ids = {**{f"@match{i}": row.id for i, row in enumerate(graph["matches"])},
           **{f"@ref{i}": row.id for i, row in enumerate(graph["refs"])},
           **{f"@tag{i}": row.id for i, row in enumerate(graph["tags"])}}
    result = search(client, **{key: ids.get(value, value) for key, value in filters.items()})
    assert result["total"] == len(expected)
    assert [item["clip"]["id"] for item in result["items"]] == [graph["clips"][i].id for i in reversed(expected)]


@pytest.mark.parametrize("params", [
    {"page": 0}, {"page": -1}, {"page": "bad"}, {"page_size": 0}, {"page_size": 101},
    {"review_status": "invalid"}, {"call_result": "invalid"}, {"start_source": "invalid"},
])
def test_invalid_search_parameters(client, params):
    response = client.get("/api/search/clips", params=params)
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)


def test_json_csv_exports_filters_encoding_and_quoting(client, reviewed_graph):
    graph = reviewed_graph
    filters = {"match_id": graph["matches"][0].id, "tag_id": graph["tags"][0].id, "review_status": "reviewed"}
    response = client.get("/api/export/reviews", params={"format": "json", **filters})
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.headers["content-disposition"] == 'attachment; filename="reviews.json"'
    assert response.json() == search(client, **filters)["items"]
    assert "拉人准确" in response.text
    item = response.json()[0]
    csv_response = client.get("/api/export/reviews", params={"format": "csv", **filters})
    assert csv_response.status_code == 200
    assert csv_response.headers["content-type"] == "text/csv; charset=utf-8"
    assert csv_response.headers["content-disposition"] == 'attachment; filename="reviews.csv"'
    assert csv_response.content.startswith(b"\xef\xbb\xbf")
    rows = list(csv.DictReader(io.StringIO(csv_response.content.decode("utf-8-sig"), newline="")))
    assert rows == [{"比赛日期": "2026-11-20", "赛事": "市级联赛", "对阵": "红队 vs 蓝队", "片段标题": "片段0",
                     "开始秒数": "10.0", "结束秒数": "25.0", "起点来源": "fallback", "复盘状态": "reviewed",
                     "判罚结论": "correct", "吹哨裁判": "责任裁判",
                     "标签列表": "、".join(tag["name"] for tag in item["review"]["tags"]),
                     "摘要": "拉人准确", "笔记": '位置合理, 视角"清楚"\n保持观察'}]
    for export_filters in ({}, {"match_id": graph["matches"][1].id}, {"tag_id": graph["tags"][3].id},
                           {"review_status": "unreviewed"}, {"match_id": "missing"}):
        expected = search(client, **export_filters)["items"]
        assert client.get("/api/export/reviews", params={"format": "json", **export_filters}).json() == expected
        csv_rows = list(csv.DictReader(io.StringIO(client.get(
            "/api/export/reviews", params={"format": "csv", **export_filters},
        ).content.decode("utf-8-sig"))))
        assert len(csv_rows) == len(expected)
    manual = next(row for row in list(csv.DictReader(io.StringIO(client.get(
        "/api/export/reviews", params={"format": "csv", "review_status": "unreviewed"},
    ).content.decode("utf-8-sig")))) if row["片段标题"].startswith("片段3"))
    assert manual["起点来源"] == "manual" and manual["复盘状态"] == "unreviewed"
    assert manual["判罚结论"] == manual["标签列表"] == manual["吹哨裁判"] == ""


def test_export_is_not_paginated(client, db_session, graph):
    template = graph["clips"][3]
    db_session.add_all([Clip(match_id=template.match_id, media_id=template.media_id,
                             title=f"额外片段{i}", start_sec=0, end_sec=1) for i in range(105)])
    db_session.commit()
    assert len(search(client)["items"]) == 20
    assert len(search(client, page_size=100)["items"]) == 100
    json_response = client.get("/api/export/reviews", params={"format": "json"})
    assert len(json_response.json()) == 111
    csv_response = client.get("/api/export/reviews", params={"format": "csv"})
    assert len(list(csv.DictReader(io.StringIO(csv_response.content.decode("utf-8-sig"))))) == 111


@pytest.mark.parametrize("params", [{"format": "xlsx"}, {"review_status": "invalid"}])
def test_invalid_export_parameters(client, params):
    response = client.get("/api/export/reviews", params=params)
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)


@pytest.mark.parametrize("has_dist", [True, False])
def test_static_assets_spa_fallback_and_api_404(settings, tmp_path, monkeypatch, has_dist):
    main = importlib.import_module("app.main")
    dist = tmp_path / "frontend" / "dist"
    if has_dist:
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_text("<html>测试 SPA</html>", encoding="utf-8")
        (dist / "assets" / "app.js").write_text("console.log('asset')", encoding="utf-8")
        (dist / "court.svg").write_text("<svg></svg>", encoding="utf-8")
        (dist.parent / "secret.txt").write_text("must not be served", encoding="utf-8")
    monkeypatch.setattr(main, "FRONTEND_DIST", dist)
    with TestClient(main.create_app(settings)) as client:
        for path in ("/", "/matches/123", "/matches/123/workbench", "/reviews"):
            response = client.get(path)
            assert response.status_code == (200 if has_dist else 404)
            if has_dist:
                assert response.text == "<html>测试 SPA</html>"
                assert response.headers["content-type"].startswith("text/html")
        for path in ("/api", "/api/not-exist", "/api/clips/missing/review"):
            response = client.get(path)
            assert response.status_code == 404
            assert response.headers["content-type"] == "application/json"
            assert set(response.json()) == {"detail"}
        assert client.get("/api/health").json()["db_ready"] is True
        assert client.put("/api/not-exist", json={}).status_code == 404
        if has_dist:
            assert client.get("/assets/app.js").text == "console.log('asset')"
            assert client.get("/assets/missing.js").status_code == 404
            assert client.get("/court.svg").text == "<svg></svg>"
            assert client.get("/%2e%2e/secret.txt").status_code == 404


def test_start_cmd_paths_port_selection_and_powershell_syntax(tmp_path):
    root = Path(__file__).resolve().parents[1]
    text = (root / "start.cmd").read_text(encoding="utf-8")
    assert 'pushd "%~dp0backend"' in text
    assert 'set "REVIEW_PYTHON=%CD%\\.venv\\Scripts\\python.exe"' in text
    assert '"%REVIEW_PYTHON%" -B -m uvicorn app.main:app --host 127.0.0.1 --port %REVIEW_PORT%' in text
    assert "sys.version_info >= (3, 11)" in text
    assert "$reviewPort = 8000" in text and "$reviewPort++" in text
    assert 'start "" /b powershell.exe -NoProfile -WindowStyle Hidden' in text
    assert "/api/health" in text
    assert (root / "backend" / ".venv" / "Scripts" / "python.exe").is_file()
    # 使用 PowerShell 自身解析脚本块，不启动 uvicorn 或浏览器。
    commands = [line.split('-Command "', 1)[1].split('"', 1)[0]
                for line in text.splitlines() if '-Command "' in line]
    scripts = tmp_path / "powershell-commands.json"
    scripts.write_text(json.dumps(commands), encoding="utf-8")
    result = subprocess.run([
        "powershell.exe", "-NoProfile", "-Command",
        "$commands = Get-Content -LiteralPath $env:REVIEW_SCRIPT_CHECK -Raw | ConvertFrom-Json; "
        "foreach ($command in $commands) { "
        "$tokens = $null; $errors = $null; "
        "[void][System.Management.Automation.Language.Parser]::ParseInput($command, [ref]$tokens, [ref]$errors); "
        "if ($errors.Count) { $errors | Out-String | Write-Error; exit 1 } }",
    ], env={**os.environ, "REVIEW_SCRIPT_CHECK": str(scripts)},
        capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
