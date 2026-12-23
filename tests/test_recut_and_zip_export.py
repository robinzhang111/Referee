import csv
import hashlib
import io
import json
from pathlib import PurePosixPath
from urllib.parse import unquote
from zipfile import ZipFile

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.db.models import Clip
from app.media import MediaError, probe_media
from app.media.ffmpeg_utils import find_executable, run_media_command
from app.services import clip_service


@pytest.fixture
def clip_with_review(client, match_payload, tmp_path):
    source = tmp_path / "source.mp4"
    run_media_command([
        find_executable("ffmpeg"), "-v", "error", "-nostdin", "-f", "lavfi", "-i",
        "testsrc2=s=96x64:r=10:d=10", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source),
    ])
    match = client.post("/api/matches", json=match_payload).json()
    original = source.read_bytes()
    upload = client.post(f"/api/matches/{match['id']}/media/upload",
                         files={"file": ("source.mp4", original, "video/mp4")})
    assert upload.status_code == 201, upload.text
    media = upload.json()["media"]
    tag = client.post("/api/tags", json={"group_name": "自定义", "name": "教学命中"})
    assert tag.status_code == 201, tag.text
    payload = {"match_id": match["id"], "media_id": media["id"], "title": "../判罚:复盘",
               "start_sec": 2.0, "end_sec": 5.0}
    response = client.post("/api/clips", json=payload)
    assert response.status_code == 201, response.text
    clip = response.json()
    url = f"/api/clips/{clip['id']}"
    review_payload = {"review_status": "reviewed", "call_result": "correct", "summary": "关键哨",
                      "notes": "裁判视角", "tag_ids": [tag.json()["id"]]}
    assert client.put(url + "/review", json={**review_payload, "notes": "第一版"}).status_code == 200
    review = client.put(url + "/review", json=review_payload).json()
    return clip, url, payload, review, original, media


def test_recut_keeps_review_history_and_updates_media(client, clip_with_review, app):
    clip, url, _, review, original, media = clip_with_review
    history = client.get(url + "/review/revisions").json()
    old_video = client.get(clip["stream_url"]).content
    old_thumbnail = client.get(clip["thumbnail_url"]).content
    with app.state.session_factory() as db:
        old_path = db.get(Clip, clip["id"]).relative_path
    result = client.patch(url + "/recut", json={"start_sec": 1, "end_sec": 6, "title": "更新标题"})
    assert result.status_code == 200, result.text
    updated = result.json()
    assert (updated["id"], updated["start_sec"], updated["end_sec"], updated["title"]) == (
        clip["id"], 1, 6, "更新标题",
    )
    new_video = client.get(updated["stream_url"]).content
    assert new_video != old_video and updated["sha256"] == hashlib.sha256(new_video).hexdigest()
    assert client.get(updated["thumbnail_url"]).content.startswith(b"\xff\xd8")
    assert updated["thumbnail_url"] != clip["thumbnail_url"] and old_thumbnail
    with app.state.session_factory() as db:
        current = db.get(Clip, clip["id"])
        path = app.state.settings.files_dir / current.relative_path
        assert probe_media(path).duration_sec == pytest.approx(5, abs=0.15)
        assert current.sha256 == updated["sha256"]
        assert current.relative_path != old_path
        assert path.parent == (app.state.settings.files_dir / old_path).parent
    assert updated["filename"] == clip["filename"]
    assert updated["stream_url"].endswith(f"?v={updated['sha256']}")
    assert updated["thumbnail_url"].endswith(f"?v={updated['sha256']}")
    assert client.get(updated["download_url"]).content == new_video
    assert client.get(media["stream_url"]).content == original
    assert client.get(url + "/review").json() == review
    assert client.get(url + "/review/revisions").json() == history
    no_title = client.patch(url + "/recut", json={"start_sec": 1.5, "end_sec": 6})
    assert no_title.status_code == 200 and no_title.json()["title"] == "更新标题"


def test_invalid_and_failed_recut_leave_old_files_and_row(client, app, clip_with_review, monkeypatch):
    clip, url, _, review, _, _ = clip_with_review
    files = app.state.settings.files_dir
    before = sorted(path.relative_to(files) for path in files.rglob("*") if path.is_file())
    old_video = client.get(clip["stream_url"]).content
    old_image = client.get(clip["thumbnail_url"]).content
    for start, end in ((5, 5), (2, 10.1), (-1, 4)):
        assert client.patch(url + "/recut", json={"start_sec": start, "end_sec": end}).status_code == 422

    def fail_thumbnail(*args, **kwargs):
        raise MediaError("test thumbnail failure")

    def fail_commit(self):
        raise HTTPException(500, "test commit failure")

    for target, method, failure, code in (
        (clip_service, "extract_thumbnail", fail_thumbnail, 422),
        (Session, "commit", fail_commit, 500),
    ):
        with monkeypatch.context() as scoped:
            scoped.setattr(target, method, failure)
            response = client.patch(url + "/recut", json={"start_sec": 1, "end_sec": 6, "title": "未发布"})
            assert response.status_code == code, response.text
        assert client.get(url).json() == {**clip, "review": review}
        assert client.get(clip["stream_url"]).content == old_video
        assert client.get(clip["thumbnail_url"]).content == old_image
        assert sorted(path.relative_to(files) for path in files.rglob("*") if path.is_file()) == before


def test_teaching_package_filters_and_reports_missing_files(client, app, clip_with_review):
    clip, _, payload, review, _, _ = clip_with_review
    other = client.post("/api/clips", json=payload).json()
    missing = client.post("/api/clips", json=payload).json()
    pending = client.post("/api/clips", json=payload).json()
    for item in (missing, pending):
        response = client.put(f"/api/clips/{item['id']}/review", json={
            "review_status": "reviewed", "call_result": "correct", "tag_ids": review["tag_ids"],
        })
        assert response.status_code == 200
    with app.state.session_factory.begin() as db:
        absent = db.get(Clip, missing["id"])
        (app.state.settings.files_dir / absent.relative_path).unlink()
        db.get(Clip, pending["id"]).status = "pending"

    filters = {"tag_id": review["tag_ids"][0], "q": "判罚", "match_id": clip["match_id"],
               "group_name": "自定义", "review_status": "reviewed",
               "call_result": "correct", "start_source": "manual"}
    search = client.get("/api/search/clips", params=filters).json()
    response = client.get("/api/export/package", params={**filters, "page_size": 1})
    assert response.status_code == 200 and response.headers["content-type"] == "application/zip"
    assert "复盘教学包.zip" in unquote(response.headers["content-disposition"])
    assert len(response.content) == int(response.headers["content-length"])
    with ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.testzip() is None
        rows = json.loads(archive.read("reviews.json"))
        assert [row["clip"]["id"] for row in rows] == [row["clip"]["id"] for row in search["items"]]
        assert {row["clip"]["id"] for row in rows} == {clip["id"], missing["id"], pending["id"]}
        assert other["id"] not in {row["clip"]["id"] for row in rows}
        packaged = next(row for row in rows if row["clip_filename"])
        path = packaged["clip_filename"]
        assert PurePosixPath(path).parent.as_posix() == "clips" and ":" not in path
        assert packaged["review"] == review
        assert archive.read(path) == client.get(clip["stream_url"]).content
        assert set(archive.namelist()) == {"reviews.csv", "reviews.json", "README.txt", path}
        csv_bytes = archive.read("reviews.csv")
        assert csv_bytes.startswith(b"\xef\xbb\xbf")
        assert {row["clip_filename"] for row in csv.DictReader(io.StringIO(csv_bytes.decode("utf-8-sig")))} == {path, ""}
        readme = archive.read("README.txt").decode()
        assert "匹配片段总数：3" in readme and "打包 MP4 数：1" in readme
        assert missing["id"] in readme and pending["id"] in readme
        assert f'"tag_id": "{review["tag_ids"][0]}"' in readme
