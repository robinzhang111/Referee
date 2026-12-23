import io
from pathlib import Path
import subprocess
import sys
import zipfile

import pytest

from app.detectors import MediaContext, NarrowbandWhistleDetector
from app.media.ffmpeg_utils import find_executable, run_media_command
from app.services import local_picker_service


def _make_whistle_wav(path: Path) -> Path:
    audio = (
        r"aevalsrc=0.05*sin(2*PI*380*t)"
        r"+0.55*between(t\,1.2\,1.65)*sin(2*PI*3200*t)"
        r"+0.55*between(t\,3.5\,3.95)*sin(2*PI*3400*t):s=16000:d=5"
    )
    run_media_command([
        find_executable("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        "-f", "lavfi", "-i", audio, "-c:a", "pcm_s16le", str(path),
    ])
    return path


def test_narrowband_cache_exact_parity_and_skips_ffmpeg(tmp_path, monkeypatch):
    wav = _make_whistle_wav(tmp_path / "sample.wav")
    cache_dir = tmp_path / "whistle_cache"
    monkeypatch.setenv("REFEREE_WHISTLE_CACHE_DIR", str(cache_dir))
    ctx = MediaContext(wav, duration_sec=5.0, has_audio=True)
    detector = NarrowbandWhistleDetector(ffmpeg_path=find_executable("ffmpeg"))

    # Cold scan populates cache
    monkeypatch.delenv("REFEREE_DISABLE_WHISTLE_CACHE", raising=False)
    cold_balanced = detector.detect(ctx, {"whistle_ratio_threshold": 0.45})
    assert len(cold_balanced) == 2
    cached_files = list(cache_dir.glob("*.npz"))
    assert len(cached_files) == 1

    # Cache hit for all three sensitivity thresholds must NOT invoke ffmpeg
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("ffmpeg should not run on cache hit")))
    hit_results = {
        thr: detector.detect(ctx, {"whistle_ratio_threshold": thr})
        for thr in (0.40, 0.45, 0.55)
    }

    # Compare bit-for-bit against uncached cold scan
    monkeypatch.undo()
    monkeypatch.setenv("REFEREE_DISABLE_WHISTLE_CACHE", "1")
    for thr, hit in hit_results.items():
        uncached = detector.detect(ctx, {"whistle_ratio_threshold": thr})
        assert hit == uncached

    # Corrupted cache falls back cleanly to cold scan
    monkeypatch.delenv("REFEREE_DISABLE_WHISTLE_CACHE", raising=False)
    monkeypatch.setenv("REFEREE_WHISTLE_CACHE_DIR", str(cache_dir))
    cached_files[0].write_bytes(b"corrupted-not-a-zip")
    recovered = detector.detect(ctx, {"whistle_ratio_threshold": 0.45})
    assert recovered == cold_balanced


def test_local_file_picker_endpoint_and_loopback_guard(client, monkeypatch):
    monkeypatch.setattr(local_picker_service, "_open_native_file_dialog", lambda kind: r"D:\录像\测试.mp4")
    res = client.post("/api/media/pick-local-file", json={"media_type": "video"})
    assert res.status_code == 200
    assert res.json() == {"cancelled": False, "path": r"D:\录像\测试.mp4"}

    monkeypatch.setattr(local_picker_service, "_open_native_file_dialog", lambda kind: None)
    cancelled = client.post("/api/media/pick-local-file", json={"media_type": "video"})
    assert cancelled.status_code == 200
    assert cancelled.json() == {"cancelled": True, "path": None}

    monkeypatch.setattr(local_picker_service, "is_loopback_host", lambda host: False)
    forbidden = client.post("/api/media/pick-local-file", json={"media_type": "video"})
    assert forbidden.status_code == 403


def test_whistle_dataset_preview_and_export_compatible_with_3090_loader(client, match_payload, tmp_path):
    # Empty state
    empty_preview = client.get("/api/system/whistle-dataset/preview")
    assert empty_preview.status_code == 200
    assert empty_preview.json()["eligible_media_count"] == 0
    assert client.get("/api/system/whistle-dataset/export").status_code == 400

    # Create match + upload synthetic audio + mark manual positive + dismissed hard negative
    match = client.post("/api/matches", json=match_payload).json()
    wav = _make_whistle_wav(tmp_path / "game.wav")
    upload = client.post(
        f"/api/matches/{match['id']}/media/upload",
        files={"file": ("game.wav", wav.read_bytes(), "audio/wav")},
    )
    assert upload.status_code == 201, upload.text
    media = upload.json()["media"]

    pos = client.post(
        f"/api/media/{media['id']}/whistle-events",
        json={"whistle_time_sec": 1.35, "suggested_start_sec": 0.2, "suggested_end_sec": 2.5},
    )
    assert pos.status_code == 201
    neg = client.post(
        f"/api/media/{media['id']}/whistle-events",
        json={"whistle_time_sec": 3.60, "suggested_start_sec": 2.5, "suggested_end_sec": 4.8},
    )
    assert neg.status_code == 201
    dismiss = client.patch(f"/api/whistle-events/{neg.json()['id']}", json={"status": "dismissed"})
    assert dismiss.status_code == 200

    preview = client.get("/api/system/whistle-dataset/preview")
    assert preview.status_code == 200
    body = preview.json()
    assert body["eligible_match_count"] == 1
    assert body["eligible_media_count"] == 1
    assert body["total_positive_whistles"] == 1
    assert body["total_hard_negatives"] == 1

    exported = client.get("/api/system/whistle-dataset/export")
    assert exported.status_code == 200
    assert exported.headers["content-type"] == "application/zip"

    extract_dir = tmp_path / "extracted_dataset"
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        names = set(archive.namelist())
        assert "manifest.csv" in names
        assert "README_TRAINING.txt" in names
        archive.extractall(extract_dir)

    # Validate exported bundle directly with training/whistle_3090/dataset.py::read_manifest
    training_dir = Path(__file__).resolve().parents[1] / "training" / "whistle_3090"
    sys.path.insert(0, str(training_dir))
    try:
        import dataset as whistle_train_dataset
        recordings = whistle_train_dataset.read_manifest(extract_dir / "manifest.csv")
    finally:
        sys.path.remove(str(training_dir))

    assert len(recordings) == 1
    assert recordings[0].whistles == (pytest.approx(1.35, abs=0.01),)
    assert recordings[0].hard_negatives == (pytest.approx(3.60, abs=0.01),)
    assert recordings[0].path.is_file()
