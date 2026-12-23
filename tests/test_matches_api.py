from datetime import datetime
import re

import pytest
from sqlalchemy import func, select

from app.db.models import (
    AnalysisRun, Clip, ClipTag, Match, MatchReferee, MediaFile, Referee, Review,
    ReviewRevision, Tag, WhistleEvent,
)


def test_match_crud_and_official_binding(client, match_payload):
    referee = client.post("/api/referees", json={"name": "张三", "level": "国家级"}).json()
    response = client.post("/api/matches", json=match_payload)
    assert response.status_code == 201
    match = response.json()
    assert re.fullmatch(r"[0-9a-f]{32}", match["id"])
    for key, value in match_payload.items():
        if key != "officials":
            assert match[key] == value
    assert match["officials"]["CC"] == {"referee_id": referee["id"], "name": "张三"}
    assert {role: item["name"] for role, item in match["officials"].items()} == match_payload["officials"]
    assert (match["media_count"], match["clip_count"], match["reviewed_clip_count"]) == (0, 0, 0)
    assert datetime.fromisoformat(match["created_at"]).utcoffset().total_seconds() == 0
    assert client.get(f"/api/matches/{match['id']}").json() == match
    assert client.get("/api/matches").json() == {"items": [match], "total": 1}
    patched = client.patch(f"/api/matches/{match['id']}", json={"notes": "已更新", "officials": {"U1": "赵六"}})
    assert patched.status_code == 200
    updated = patched.json()
    assert updated["notes"] == "已更新"
    assert updated["officials"]["CC"] == match["officials"]["CC"]
    assert updated["officials"]["U1"]["name"] == "赵六"
    assert updated["officials"]["U2"] == match["officials"]["U2"]
    assert updated["updated_at"] >= match["updated_at"]
    assert client.delete(f"/api/matches/{match['id']}").status_code == 204
    assert client.get(f"/api/matches/{match['id']}").status_code == 404
    assert client.get("/api/matches").json() == {"items": [], "total": 0}
    assert all(item["match_count"] == 0 for item in client.get("/api/referees").json()["items"])


def test_3v3_and_format_change_are_atomic(client, match_payload):
    payload = {**match_payload, "match_format": "3v3"}
    assert client.post("/api/matches", json=payload).status_code == 422
    assert client.get("/api/referees").json() == {"items": []}
    payload["officials"] = {"CC": " 张三 ", "U1": "李四", "U2": " "}
    match = client.post("/api/matches", json=payload).json()
    assert set(match["officials"]) == {"CC", "U1"}
    assert match["officials"]["CC"]["name"] == "张三"
    path = f"/api/matches/{match['id']}"
    assert client.patch(path, json={"officials": {"U2": "不应创建"}, "notes": "无效更新"}).status_code == 422
    assert client.get(path).json()["notes"] == match["notes"]
    assert client.get("/api/referees", params={"q": "不应创建"}).json() == {"items": []}
    assert client.patch(path, json={"match_format": "5v5", "officials": {"U2": "王五"}}).status_code == 200
    assert client.patch(path, json={"match_format": "3v3"}).status_code == 422
    assert client.get(path).json()["match_format"] == "5v5"
    response = client.patch(path, json={"match_format": "3v3", "officials": {"U2": ""}})
    assert response.status_code == 200
    assert response.json()["match_format"] == "3v3"
    assert set(response.json()["officials"]) == {"CC", "U1"}


@pytest.mark.parametrize("keyword", ["市级", "红队", "蓝队", "甲组"])
def test_match_keyword_filters(client, match_payload, keyword):
    match = client.post("/api/matches", json=match_payload).json()
    client.post("/api/matches", json={"match_format": "3v3", "match_date": "2026-11-21", "home_team": "A", "away_team": "B"})
    result = client.get("/api/matches", params={"q": keyword}).json()
    assert result["total"] == 1
    assert result["items"][0]["id"] == match["id"]


def test_match_filters_order_and_literal_search(client, match_payload):
    oldest = client.post("/api/matches", json={**match_payload, "match_date": "2026-11-19"}).json()
    first = client.post("/api/matches", json=match_payload).json()
    newest = client.post("/api/matches", json={
        **match_payload, "match_format": "3v3", "officials": {"CC": "赵六"}, "event_name": "街头3v3",
    }).json()
    assert [item["id"] for item in client.get("/api/matches").json()["items"]] == [newest["id"], first["id"], oldest["id"]]
    assert client.get("/api/matches", params={"match_date": "2026-11-20"}).json()["total"] == 2
    assert client.get("/api/matches", params={"match_format": "3v3"}).json()["items"] == [newest]
    referee_id = first["officials"]["CC"]["referee_id"]
    assert client.get("/api/matches", params={"referee_id": referee_id}).json()["total"] == 2
    combined = client.get("/api/matches", params={"match_date": "2026-11-20", "referee_id": referee_id, "q": "市级", "match_format": "5v5"})
    assert combined.json()["items"] == [first]
    assert client.get("/api/matches", params={"referee_id": "missing"}).json()["total"] == 0
    assert client.get("/api/matches", params={"q": "%"}).json()["total"] == 0
    assert client.get("/api/matches", params={"match_format": "invalid"}).status_code == 422
    assert client.get("/api/matches", params={"match_date": "2026-02-30"}).status_code == 422


def test_match_counts_and_full_cascade(client, db_session, populated_graph):
    graph = populated_graph
    path = f"/api/matches/{graph['match'].id}"
    match = client.get(path).json()
    assert (match["media_count"], match["clip_count"], match["reviewed_clip_count"]) == (1, 3, 1)
    assert client.get("/api/matches").json()["items"] == [match]
    assert client.delete(path).status_code == 204
    db_session.expire_all()
    for model in (Match, MatchReferee, MediaFile, AnalysisRun, WhistleEvent, Clip, Review, ClipTag, ReviewRevision):
        assert db_session.scalar(select(func.count()).select_from(model)) == 0, model.__tablename__
    assert db_session.scalar(select(func.count()).select_from(Referee)) == 1
    assert db_session.scalar(select(func.count()).select_from(Tag)) == 30


@pytest.mark.parametrize("method", ["get", "patch", "delete"])
def test_missing_match(client, method):
    kwargs = {"json": {"notes": "test"}} if method == "patch" else {}
    response = getattr(client, method)("/api/matches/missing", **kwargs)
    assert response.status_code == 404
    assert isinstance(response.json()["detail"], str)


@pytest.mark.parametrize("change", [
    {"match_format": "4v4"}, {"match_date": "2026-02-30"}, {"home_team": " "},
    {"away_team": None}, {"officials": {"XX": "张三"}}, {"officials": None},
])
def test_invalid_match_payloads(client, match_payload, change):
    response = client.post("/api/matches", json={**match_payload, **change})
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)
    assert client.get("/api/matches").json()["total"] == 0


def test_patch_null_is_rejected(client, match_payload):
    match = client.post("/api/matches", json=match_payload).json()
    for field in ("notes", "match_format", "officials", "match_date"):
        assert client.patch(f"/api/matches/{match['id']}", json={field: None}).status_code == 422



def test_storage_folder_reserves_disk_and_database_sequences(client, settings, match_payload):
    payload = {**match_payload, "event_name": "", "home_team": "红/队"}
    prefix = "2026-11-20_红-队VS蓝队"
    (settings.files_dir / f"{prefix}_03").mkdir()
    first = client.post("/api/matches", json=payload).json()
    second = client.post("/api/matches", json=payload).json()
    assert first["storage_folder"] == f"{prefix}_04"
    assert second["storage_folder"] == f"{prefix}_05"
    assert second["storage_path"] == str(settings.files_dir / f"{prefix}_05")

    url = f"/api/matches/{first['id']}"
    updated = client.patch(url, json={"event_name": "冠军杯"}).json()
    folder = "2026-11-20_冠军杯_红-队VS蓝队_01"
    assert updated["storage_folder"] == folder
    document = client.post(url + "/media/upload", files={"file": ("notes.txt", b"notes")}).json()["media"]
    updated = client.patch(url, json={"home_team": "绿队"}).json()
    assert updated["storage_folder"] == folder
    saved = settings.files_dir / folder / "原始素材" / "2026-11-20_冠军杯_红-队VS蓝队_文档1.txt"
    assert saved.read_bytes() == client.get(document["download_url"]).content == b"notes"
    summary = client.get("/api/system/storage-summary").json()
    assert summary["files_dir"] == str(settings.files_dir)
    assert summary["data_dir"] == str(settings.data_dir)
    assert summary["matches"][0]["storage_folder"] == folder
    assert summary["categories"]["matches"] == 5
