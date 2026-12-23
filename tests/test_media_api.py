import hashlib
import json
from datetime import datetime
from urllib.parse import unquote

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import AnalysisRun, Clip, ClipTag, Match, MediaFile, Review, ReviewRevision, WhistleEvent
from app.media import MediaError
from app.media.ffmpeg_utils import find_executable, run_media_command
from app.services import media_service


def ffmpeg(*arguments):
    return run_media_command([
        find_executable("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        *(str(argument) for argument in arguments),
    ])


@pytest.fixture
def synthetic_media(tmp_path):
    source = tmp_path / "sources"
    source.mkdir()
    paths = {name: source / filename for name, filename in {
        "video": "原始比赛.mp4", "silent": "无音轨.mp4", "audio": "音频.wav",
        "scoresheet": "记录表.png", "replacement_png": "新版.png", "replacement_jpg": "新版.jpg",
    }.items()}
    ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=30:duration=4",
        "-f", "lavfi", "-i", "sine=frequency=3000:sample_rate=48000:duration=4",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-movflags", "+faststart", "-shortest", paths["video"],
    )
    ffmpeg("-i", paths["video"], "-map", "0:v:0", "-c:v", "copy", "-an", paths["silent"])
    ffmpeg("-i", paths["video"], "-vn", "-c:a", "pcm_s16le", paths["audio"])
    for name, color in (("scoresheet", "red"), ("replacement_png", "blue"), ("replacement_jpg", "blue")):
        ffmpeg("-f", "lavfi", "-i", f"color=c={color}:s=160x90", "-frames:v", "1", paths[name])
    return paths


@pytest.fixture
def match_id(client, match_payload):
    response = client.post("/api/matches", json=match_payload)
    assert response.status_code == 201
    return response.json()["id"]


def upload(client, match_id, source, **fields):
    with source.open("rb") as stream:
        return client.post(
            f"/api/matches/{match_id}/media/upload", data=fields,
            files={"file": (source.name, stream, "application/octet-stream")},
        )


def stored_paths(settings):
    return {path for path in settings.files_dir.rglob("*") if path.is_file()}


def test_storage_directories_created(client, settings):
    assert settings.files_dir == settings.data_dir / "files"
    assert (settings.files_dir / "导出文件").is_dir()


def test_list_media_for_existing_match(client, match_payload):
    match = client.post("/api/matches", json=match_payload).json()
    response = client.get(f"/api/matches/{match['id']}/media")
    assert response.status_code == 200
    assert response.json() == {"items": []}


def test_video_upload_metadata_waveform_and_duplicate(client, settings, db_session, match_id, synthetic_media):
    source = synthetic_media["video"]
    original = source.read_bytes()
    response = upload(client, match_id, source, camera_label="主机位", period_label="Q1", notes="测试")
    assert response.status_code == 201
    assert response.json()["duplicate"] is False
    media = response.json()["media"]
    assert set(media) == {
        "id", "match_id", "media_type", "original_name", "display_name", "file_size", "sha256",
        "duration_sec", "fps", "width", "height", "has_audio", "has_waveform", "camera_label",
        "period_label", "notes", "imported_at", "stream_url", "download_url", "waveform_url",
        "source_mode", "external_path",
    }
    assert media["source_mode"] == "managed"
    assert media["external_path"] is None
    assert media["match_id"] == match_id
    assert media["media_type"] == "video"
    assert media["original_name"] == source.name
    assert media["display_name"] == "2026-11-20_市级联赛_红队VS蓝队_视频1.mp4"
    assert media["file_size"] == len(original)
    assert media["sha256"] == hashlib.sha256(original).hexdigest()
    assert media["duration_sec"] == pytest.approx(4, abs=0.1)
    assert (media["fps"], media["width"], media["height"]) == (30, 320, 240)
    assert media["has_audio"] is True and media["has_waveform"] is True
    assert (media["camera_label"], media["period_label"], media["notes"]) == ("主机位", "Q1", "测试")
    assert datetime.fromisoformat(media["imported_at"]).utcoffset().total_seconds() == 0
    for route in ("stream", "download", "waveform"):
        assert media[f"{route}_url"] == f"/api/media/{media['id']}/{route}"
    row = db_session.get(MediaFile, media["id"])
    folder = client.get(f"/api/matches/{match_id}").json()["storage_folder"]
    assert row.relative_path == f"{folder}/原始素材/{media['display_name']}"
    assert row.waveform_path == f"{folder}/.cache/{media['id']}.waveform.json"
    assert (settings.files_dir / row.relative_path).read_bytes() == original
    waveform = client.get(media["waveform_url"])
    assert waveform.status_code == 200
    data = waveform.json()
    assert data["media_id"] == media["id"]
    assert data["duration_sec"] == pytest.approx(4, abs=0.1)
    assert data["sample_interval_sec"] == 0.1
    assert 39 <= len(data["peaks"]) <= 42
    assert all(0 <= peak <= 1 for peak in data["peaks"]) and max(data["peaks"]) > 0.05
    assert json.loads((settings.files_dir / row.waveform_path).read_text()) == {
        key: value for key, value in data.items() if key != "media_id"
    }
    before = stored_paths(settings)
    duplicate = upload(client, match_id, source, notes="不会覆盖")
    assert duplicate.status_code == 200
    assert duplicate.json() == {"duplicate": True, "media": media}
    assert stored_paths(settings) == before
    assert client.get(f"/api/matches/{match_id}/media").json() == {"items": [media]}
    assert source.read_bytes() == original


@pytest.mark.parametrize("kind", ["silent", "audio", "scoresheet"])
def test_other_media_types(client, match_id, synthetic_media, kind):
    response = upload(client, match_id, synthetic_media[kind])
    assert response.status_code == 201
    media = response.json()["media"]
    assert media["media_type"] == ("video" if kind == "silent" else kind)
    assert media["has_audio"] is (kind == "audio")
    assert media["has_waveform"] is (kind == "audio")
    if kind == "audio":
        assert media["display_name"] == "2026-11-20_市级联赛_红队VS蓝队_音频1.wav"
        assert media["width"] is None and media["height"] is None and media["fps"] is None
        assert client.get(media["waveform_url"]).json()["peaks"]
    else:
        assert media["waveform_url"] is None
        assert client.get(f"/api/media/{media['id']}/waveform").status_code == 404


@pytest.mark.parametrize("replacement", ["replacement_png", "replacement_jpg", "scoresheet"])
def test_scoresheet_replacement(client, settings, db_session, match_id, synthetic_media, replacement):
    first = upload(client, match_id, synthetic_media["scoresheet"]).json()["media"]
    old_path = settings.files_dir / db_session.get(MediaFile, first["id"]).relative_path
    second = upload(client, match_id, synthetic_media[replacement], media_type="scoresheet")
    assert second.status_code == 201
    assert second.json()["duplicate"] is False
    media = second.json()["media"]
    assert media["id"] != first["id"]
    assert client.get(f"/api/matches/{match_id}/media").json() == {"items": [media]}
    db_session.expire_all()
    assert db_session.get(MediaFile, first["id"]) is None
    assert old_path.exists() is (replacement != "replacement_jpg")
    assert client.get(media["download_url"]).content == synthetic_media[replacement].read_bytes()
    assert len(stored_paths(settings)) == 1


@pytest.mark.parametrize("stage", ["probe_media", "extract_waveform", "commit"])
def test_failed_upload_preserves_old_scoresheet_and_cleans_files(
    client, settings, db_session, match_id, synthetic_media, monkeypatch, stage,
):
    original = upload(client, match_id, synthetic_media["scoresheet"]).json()["media"]
    before = {path: path.read_bytes() for path in stored_paths(settings)}

    def fail(*args, **kwargs):
        if stage == "commit":
            raise IntegrityError("insert", {}, RuntimeError("simulated commit failure"))
        raise MediaError("simulated media failure")

    with monkeypatch.context() as patch:
        patch.setattr(Session if stage == "commit" else media_service, stage, fail)
        # An audio-bearing replacement also exercises partial waveform cleanup.
        source = synthetic_media["video"] if stage == "extract_waveform" else synthetic_media["replacement_png"]
        response = upload(client, match_id, source, media_type="video" if stage == "extract_waveform" else "scoresheet")
        assert response.status_code == (409 if stage == "commit" else 422)
        assert isinstance(response.json()["detail"], str)
    assert {path: path.read_bytes() for path in stored_paths(settings)} == before
    assert client.get(f"/api/matches/{match_id}/media").json() == {"items": [original]}
    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(MediaFile)) == 1


def test_document_upload_sort_and_cross_match_deduplication(client, settings, match_id, match_payload, tmp_path):
    document = tmp_path / "说明.txt"
    document.write_text("比赛说明", encoding="utf-8")
    first = upload(client, match_id, document).json()["media"]
    second_source = tmp_path / "补充.txt"
    second_source.write_text("补充内容", encoding="utf-8")
    second = upload(client, match_id, second_source, media_type="doc").json()["media"]
    assert first["media_type"] == "doc" and first["display_name"] == "2026-11-20_市级联赛_红队VS蓝队_文档1.txt"
    assert second["display_name"] == "2026-11-20_市级联赛_红队VS蓝队_文档2.txt"
    assert first["duration_sec"] is None and first["waveform_url"] is None
    assert client.get(f"/api/matches/{match_id}/media").json()["items"] == [first, second]
    other_match = client.post("/api/matches", json=match_payload).json()["id"]
    other = upload(client, other_match, document)
    assert other.status_code == 201 and other.json()["media"]["id"] != first["id"]
    assert len(stored_paths(settings)) == 3


def test_video_number_collision_does_not_overwrite(client, settings, db_session, match_id, synthetic_media):
    first = upload(client, match_id, synthetic_media["video"]).json()["media"]
    second = upload(client, match_id, synthetic_media["silent"]).json()["media"]
    second_path = settings.files_dir / db_session.get(MediaFile, second["id"]).relative_path
    before = second_path.read_bytes()
    assert client.delete(f"/api/media/{first['id']}").status_code == 204
    third = upload(client, match_id, synthetic_media["video"])
    assert third.status_code == 201
    assert second["display_name"].endswith("视频2.mp4")
    assert third.json()["media"]["display_name"].endswith("视频3.mp4")
    assert second_path.read_bytes() == before


def test_stream_ranges_and_download(client, match_id, synthetic_media):
    source = synthetic_media["video"].read_bytes()
    media = upload(client, match_id, synthetic_media["video"]).json()["media"]
    total = len(source)
    response = client.get(media["stream_url"])
    assert response.status_code == 200 and response.content == source
    assert response.headers["accept-ranges"] == "bytes"
    assert response.headers["content-type"] == "video/mp4"
    assert int(response.headers["content-length"]) == total
    assert "content-range" not in response.headers
    for header, start, end in (
        ("bytes=0-15", 0, 15), ("bytes=32-", 32, total - 1), ("bytes=-20", total - 20, total - 1),
        (f"bytes={total - 10}-{total + 50}", total - 10, total - 1),
    ):
        partial = client.get(media["stream_url"], headers={"Range": header})
        assert partial.status_code == 206
        assert partial.headers["accept-ranges"] == "bytes"
        assert partial.headers["content-range"] == f"bytes {start}-{end}/{total}"
        assert int(partial.headers["content-length"]) == end - start + 1
        assert partial.content == source[start:end + 1]
    for header in (f"bytes={total}-", "bytes=20-10", "bytes=0-1,4-5", "items=0-1", "bytes=-0", "garbage"):
        invalid = client.get(media["stream_url"], headers={"Range": header})
        assert invalid.status_code == 416
        assert invalid.headers["content-range"] == f"bytes */{total}"
        assert isinstance(invalid.json()["detail"], str)
    attachment = client.get(media["download_url"])
    assert attachment.status_code == 200 and attachment.content == source
    disposition = attachment.headers["content-disposition"]
    assert disposition.startswith("attachment; filename*=UTF-8''")
    assert unquote(disposition.split("''", 1)[1]) == media["display_name"]


def test_patch_only_explicit_fields_and_reject_null(client, settings, match_id, synthetic_media):
    media = upload(client, match_id, synthetic_media["video"], camera_label="主机位", notes="原笔记").json()["media"]
    before = stored_paths(settings)
    url = f"/api/media/{media['id']}"
    response = client.patch(url, json={"display_name": "中文回放.mp4", "period_label": "Q2", "notes": ""})
    assert response.status_code == 200
    expected = {**media, "display_name": "中文回放.mp4", "period_label": "Q2", "notes": ""}
    assert response.json() == expected
    assert client.patch(url, json={}).json() == expected
    for field in ("display_name", "camera_label", "period_label", "notes"):
        assert client.patch(url, json={field: None}).status_code == 422
    assert client.patch(url, json={"relative_path": "../outside"}).status_code == 422
    assert client.get(f"/api/matches/{match_id}/media").json()["items"] == [expected]
    assert stored_paths(settings) == before
    assert "中文回放.mp4" in unquote(client.get(media["download_url"]).headers["content-disposition"])


def test_missing_disk_files_and_waveform(client, settings, db_session, match_id, synthetic_media):
    media = upload(client, match_id, synthetic_media["video"]).json()["media"]
    row = db_session.get(MediaFile, media["id"])
    (settings.files_dir / row.waveform_path).unlink()
    assert client.get(media["waveform_url"]).status_code == 404
    listed = client.get(f"/api/matches/{match_id}/media").json()["items"][0]
    assert listed["has_waveform"] is False and listed["waveform_url"] is None
    (settings.files_dir / row.relative_path).unlink()
    for url in (media["stream_url"], media["download_url"]):
        assert client.get(url).status_code == 404
    assert client.delete(f"/api/media/{media['id']}").status_code == 204
    assert not stored_paths(settings)


@pytest.mark.parametrize("delete_match", [False, True])
def test_delete_cleans_cascade_and_artifacts(client, settings, db_session, populated_graph, delete_match):
    graph = populated_graph
    media, match = graph["media"], graph["match"]
    media.waveform_path = f"matches/{match.id}/waveform.json"
    media.relative_path = f"matches/{match.id}/original.mp4"
    relatives = [media.relative_path, media.waveform_path]
    for clip in graph["clips"]:
        clip.relative_path = f"clips/{match.id}/{clip.id}.mp4"
        clip.thumbnail_path = f"clips/{match.id}/{clip.id}.jpg"
        relatives.extend((clip.relative_path, clip.thumbnail_path))
    db_session.commit()
    for relative in relatives:
        path = settings.files_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"isolated artifact")
    untouched = settings.files_dir / "导出文件" / "keep.txt"
    untouched.write_bytes(b"keep")
    target = f"/api/matches/{match.id}" if delete_match else f"/api/media/{media.id}"
    response = client.delete(target)
    assert response.status_code == 204 and not response.content
    assert all(not (settings.files_dir / relative).exists() for relative in relatives)
    if delete_match:
        assert not (settings.files_dir / "matches" / match.id).exists()
        assert not (settings.files_dir / "clips" / match.id).exists()
    db_session.expire_all()
    for model in (MediaFile, AnalysisRun, WhistleEvent, Clip, Review, ClipTag, ReviewRevision):
        assert db_session.scalar(select(func.count()).select_from(model)) == 0
    assert db_session.scalar(select(func.count()).select_from(Match)) == (0 if delete_match else 1)
    assert untouched.read_bytes() == b"keep"


@pytest.mark.parametrize("route,method", [
    ("/api/matches/missing/media", "get"), ("/api/media/missing", "delete"),
    ("/api/media/missing/stream", "get"), ("/api/media/missing/download", "get"),
    ("/api/media/missing/waveform", "get"), ("/api/media/missing", "patch"),
])
def test_missing_resources(client, route, method):
    response = getattr(client, method)(route, **({"json": {"notes": "test"}} if method == "patch" else {}))
    assert response.status_code == 404
    assert isinstance(response.json()["detail"], str)


def test_invalid_uploads_leave_no_files(client, settings, match_id):
    for target, fields, expected in (
        ("missing", {}, 404), (match_id, {"media_type": "invalid"}, 422),
        (match_id, {"media_type": "video"}, 422),
    ):
        response = client.post(
            f"/api/matches/{target}/media/upload", data=fields,
            files={"file": ("invalid.mp4", b"not valid media", "video/mp4")},
        )
        assert response.status_code == expected
        assert isinstance(response.json()["detail"], str)
        assert not stored_paths(settings)
    assert client.post(f"/api/matches/{match_id}/media/upload").status_code == 422
    assert client.get(f"/api/matches/{match_id}/media").json() == {"items": []}


def test_empty_document_and_untrusted_filename(client, settings, match_id):
    response = client.post(
        f"/api/matches/{match_id}/media/upload", data={"media_type": "doc"},
        files={"file": ("../../outside.txt", b"", "text/plain")},
    )
    assert response.status_code == 201
    media = response.json()["media"]
    assert media["display_name"] == "2026-11-20_市级联赛_红队VS蓝队_文档1.txt"
    assert len(stored_paths(settings)) == 1
    stream = client.get(media["stream_url"])
    assert stream.status_code == 200 and stream.content == b"" and stream.headers["content-length"] == "0"
    assert client.get(media["stream_url"], headers={"Range": "bytes=0-0"}).status_code == 416


def test_unsafe_stored_path_is_rejected(client, settings, db_session, populated_graph, tmp_path):
    media = populated_graph["media"]
    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"must be retained")
    media.relative_path = "../../outside.mp4"
    db_session.commit()
    for method, suffix in (("get", "/stream"), ("get", "/download"), ("delete", "")):
        response = getattr(client, method)(f"/api/media/{media.id}{suffix}")
        assert response.status_code == 400
    assert outside.read_bytes() == b"must be retained"
    assert client.get(f"/api/matches/{media.match_id}/media").json()["items"][0]["id"] == media.id
