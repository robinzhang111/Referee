import csv
import io
import json
from pathlib import Path
import re
from types import SimpleNamespace
from zipfile import ZipFile

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
import pytest
from sqlalchemy import inspect, select, text

from app.db.base import Base
from app.db.models import ClipKeyframe
from app.db.session import create_db_engine
from app.media.ffmpeg_utils import find_executable, run_media_command
from app.services import analysis_service, clip_service


def test_keyframe_migration(tmp_path):
    backend = Path(__file__).resolve().parents[1] / "backend"
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "alembic"))
    engine = create_db_engine(tmp_path / "upgrade.sqlite3")

    def migrate(action, version):
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            action(config, version)

    try:
        migrate(command.upgrade, "0003")
        assert not inspect(engine).has_table("clip_keyframes")
        migrate(command.upgrade, "0004")
        with engine.connect() as db:
            table = inspect(db)
            assert db.scalar(text("SELECT version_num FROM alembic_version")) == "0004"
            index, = table.get_indexes("clip_keyframes")
            assert (index["name"], index["column_names"]) == ("ix_clip_keyframes_clip_id", ["clip_id"])
            foreign_key, = table.get_foreign_keys("clip_keyframes")
            assert foreign_key["referred_table"] == "clips" and foreign_key["options"]["ondelete"] == "CASCADE"
        migrate(command.upgrade, "head")
        with engine.connect() as db:
            assert compare_metadata(MigrationContext.configure(db), Base.metadata) == []
        migrate(command.downgrade, "0003")
        with engine.connect() as db:
            assert db.scalar(text("SELECT version_num FROM alembic_version")) == "0003"
            assert not inspect(db).has_table("clip_keyframes")
            assert "ix_clips_match_status" in {index["name"] for index in inspect(db).get_indexes("clips")}
    finally:
        engine.dispose()


@pytest.fixture(scope="module")
def images(tmp_path_factory):
    folder = tmp_path_factory.mktemp("images")
    result = {}
    for ext in ("png", "jpg"):
        path = folder / f"frame.{ext}"
        run_media_command([find_executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                           "color=c=red:s=32x32", "-frames:v", "1", "-threads", "1", str(path)])
        result[ext] = path.read_bytes()
    return result


def upload(client, url, data, frame="3.42", caption="拉拽腰部"):
    return client.post(url, files={"image": ("misleading.txt", data, "text/plain")},
                       data={"frame_sec": frame, "caption": caption})


def test_keyframes_crud_and_orphans(client, settings, app, populated_graph, images):
    clip, other, _ = populated_graph["clips"]
    url = f"/api/clips/{clip.id}/keyframes"
    first = upload(client, url, images["png"])
    second = upload(client, url, images["jpg"], frame="1")
    third = upload(client, url, images["png"], frame="1", caption="")
    assert [r.status_code for r in (first, second, third)] == [201] * 3
    first, second, third = [r.json() for r in (first, second, third)]
    assert client.get(url).json() == {"items": [second, third, first]}
    assert first["caption"] == "拉拽腰部" and first["frame_sec"] == 3.42 and third["caption"] == ""
    assert re.fullmatch(r"[a-f0-9]{32}", first["id"])
    assert first["created_at"].endswith("Z")
    for row, ext, kind in ((first, "png", "png"), (second, "jpg", "jpeg")):
        response = client.get(row["image_url"])
        assert response.status_code == 200 and response.headers["content-type"] == f"image/{kind}"
        assert response.content == images[ext]
    cross = f"/api/clips/{other.id}/keyframes/{first['id']}"
    assert client.get(cross + "/image").status_code == 404
    assert client.delete(cross).status_code == 404
    assert client.get("/api/clips/missing/keyframes").status_code == 404
    assert upload(client, "/api/clips/missing/keyframes", images["png"]).status_code == 404

    folder = client.get(f"/api/matches/{clip.match_id}").json()["storage_folder"]
    relative = f"{folder}/关键帧/_关键帧01.png"
    assert (settings.files_dir / folder / "关键帧/_关键帧02.jpg").is_file()
    path = settings.files_dir / relative
    orphan = path.with_name("orphan.png")
    orphan.write_bytes(b"old")
    preview = client.get("/api/system/orphans").json()
    assert [item["relative_path"] for item in preview["items"]] == [orphan.relative_to(settings.files_dir).as_posix()]
    clean = client.post("/api/system/orphans/clean", json={
        "confirm": True, "relative_paths": [relative, preview["items"][0]["relative_path"]],
    })
    assert clean.json() == {"deleted_count": 1, "freed_bytes": 3}
    assert path.is_file() and not orphan.exists()
    summary = client.get("/api/system/storage-summary").json()
    assert summary["categories"]["clips"] == summary["matches"][0]["clip_bytes"] == (
        2 * len(images["png"]) + len(images["jpg"])
    )

    assert client.delete(f"{url}/{first['id']}").status_code == 204
    assert not path.exists() and client.get(first["image_url"]).status_code == 404
    assert client.delete(f"/api/clips/{clip.id}").status_code == 204
    assert list(path.parent.iterdir()) == []
    with app.state.session_factory() as db:
        assert db.scalars(select(ClipKeyframe).where(ClipKeyframe.clip_id == clip.id)).all() == []


def test_keyframe_rejects_invalid_uploads(client, settings, populated_graph, images):
    clip = populated_graph["clips"][0]
    url = f"/api/clips/{clip.id}/keyframes"
    for data, frame in ((b"", "0"), (b"<script>", "0"), (images["png"], "-1"),
                        (images["png"], "nan"), (images["png"] + bytes(10 * 1024 * 1024), "0")):
        response = upload(client, url, data, frame)
        assert response.status_code == 422, response.text
    assert client.get(url).json() == {"items": []}
    assert not (settings.files_dir / "clips" / clip.match_id).exists()


def test_keyframe_failed_write_rolls_back(client, settings, populated_graph, images, monkeypatch):
    def fail(*args):
        raise OSError("disk failure")

    monkeypatch.setattr(clip_service, "write_stream_atomic", fail)
    url = f"/api/clips/{populated_graph['clips'][0].id}/keyframes"
    with pytest.raises(OSError, match="disk failure"):
        upload(client, url, images["png"])
    assert client.get(url).json() == {"items": []}
    assert list(settings.files_dir.rglob("*_kf_*")) == []


def test_keyframe_package_and_match_delete(client, settings, app, populated_graph, images):
    match = populated_graph["match"]
    clip = populated_graph["clips"][0]
    url = f"/api/clips/{clip.id}/keyframes"
    for ext, frame in (("jpg", "2"), ("png", "1")):
        assert upload(client, url, images[ext], frame=frame).status_code == 201
    response = client.get("/api/export/package", params={"match_id": match.id})
    assert response.status_code == 200
    with ZipFile(io.BytesIO(response.content)) as package:
        reviews = json.loads(package.read("reviews.json"))
        row = next(item for item in reviews if item["clip"]["id"] == clip.id)
        png, jpg = row["keyframes"]
        assert re.fullmatch(r"keyframes/\d{4}_[^/]+_kf1\.png", png)
        assert re.fullmatch(r"keyframes/\d{4}_[^/]+_kf2\.jpg", jpg)
        assert package.read(png) == images["png"] and package.read(jpg) == images["jpg"]
        csv_bytes = package.read("reviews.csv")
        assert csv_bytes.startswith(b"\xef\xbb\xbf")
        csv_rows = list(csv.DictReader(io.StringIO(csv_bytes.decode("utf-8-sig"))))
        assert [item["keyframe_filenames"] for item in csv_rows if item["keyframe_filenames"]] == [f"{png};{jpg}"]
        assert all(item["keyframes"] == [] for item in reviews if item is not row)
    assert client.delete(f"/api/matches/{match.id}").status_code == 204
    assert not (settings.files_dir / "clips" / match.id).exists()
    with app.state.session_factory() as db:
        assert db.scalars(select(ClipKeyframe)).all() == []


@pytest.fixture
def detector_calls(settings, populated_graph, monkeypatch, tmp_path):
    monkeypatch.setenv("REFEREE_MODELS_DIR", str(tmp_path / "no-weights"))
    media = populated_graph["media"]
    path = settings.files_dir / media.relative_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"detector spy input")
    calls = []

    def resolve(name, kind, weights):
        def detect(ctx, params=None, on_progress=None):
            assert ctx.media_path == path
            calls.append(params)
            return []

        assert kind == "whistle"
        return SimpleNamespace(info=SimpleNamespace(name=name, version="1.0",
                                                    default_params={"search_windows": None}),
                               detect=detect)

    monkeypatch.setattr(analysis_service, "resolve_detector", resolve)
    return f"/api/media/{media.id}", calls


def call_detectors(client, media_url, options):
    targeted = client.post(media_url + "/targeted-whistle-search", json={
        **options, "windows": [{"center_sec": 20, "radius_sec": 5}],
    })
    assert targeted.status_code == 201, targeted.text
    analysis = client.post(media_url + "/analysis-runs", json={
        **options, "run_type": "whistle", "possession_detector": None,
    })
    assert analysis.status_code == 202, analysis.text
    stream = client.get(f"/api/analysis-runs/{analysis.json()['id']}/events-stream")
    events = [json.loads(line[6:]) for line in stream.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["status"] == "completed", events


@pytest.mark.parametrize("sensitivity,baseline,onnx", [
    ("conservative", (0.68, 0.52), (0.35, 0.18)),
    ("balanced", (0.55, 0.42), (0.20, 0.10)),
    ("sensitive", (0.40, 0.30), (0.10, 0.05)),
])
@pytest.mark.parametrize("name", ["baseline_narrowband", "onnx_frame_mn10", "onnx_ced_tiny"])
def test_sensitivity_presets(client, detector_calls, name, sensitivity, baseline, onnx):
    media_url, calls = detector_calls
    if name == "baseline_narrowband":
        expected = dict(zip(("whistle_ratio_threshold", "min_tonality"), baseline))
    else:
        expected = dict(zip(("onset_threshold", "offset_threshold"), onnx))
        if sensitivity == "sensitive":
            expected["min_duration_sec"] = 0.08
    call_detectors(client, media_url, {"whistle_detector": name, "sensitivity": sensitivity})
    assert calls == [expected | {"search_windows": [(15, 25)]}, expected]


def test_sensitivity_preserves_defaults_and_overrides(client, detector_calls):
    media_url, calls = detector_calls
    options = {"whistle_detector": "onnx_frame_mn10"}
    call_detectors(client, media_url, options)
    assert calls == [{"search_windows": [(15, 25)]}, {}]
    calls.clear()
    call_detectors(client, media_url, options | {
        "sensitivity": "sensitive", "params": {"whistle_params": {"onset_threshold": 0.8}},
    })
    expected = {"onset_threshold": 0.8, "offset_threshold": 0.05, "min_duration_sec": 0.08}
    assert calls == [expected | {"search_windows": [(15, 25)]}, expected]
    calls.clear()
    call_detectors(client, media_url, options | {
        "sensitivity": "balanced", "params": {"offset_threshold": 0.15},
    })
    expected = {"onset_threshold": 0.20, "offset_threshold": 0.15}
    assert calls == [expected | {"search_windows": [(15, 25)]}, expected]
    invalid = {"sensitivity": "maximum"}
    assert client.post(media_url + "/analysis-runs", json=invalid).status_code == 422
    assert client.post(media_url + "/targeted-whistle-search", json={
        **invalid, "windows": [{"center_sec": 20}],
    }).status_code == 422
