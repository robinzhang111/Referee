"""Run the built SPA and full review workflow against an isolated Uvicorn process."""

import argparse
from contextlib import closing
import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
SERVER_CODE = """
import faulthandler
import sys
import threading
import uvicorn

faulthandler.dump_traceback_later(float(sys.argv[1]))
# Warm the NumPy runtime in the main thread before the visual worker starts.
import numpy

server = uvicorn.Server(uvicorn.Config("app.main:app", host="127.0.0.1", port=0))
def stop_on_stdin():
    sys.stdin.readline()
    server.should_exit = True
threading.Thread(target=stop_on_stdin, daemon=True).start()
server.run()
faulthandler.cancel_dump_traceback_later()
"""


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def _expect(response, status):
    require(response.status_code == status,
            f"{response.request.method} {response.request.url.path}: "
            f"expected HTTP {status}, got {response.status_code}: {response.text[:450]}")
    return response


def _make_video(path):
    video = "color=c=blue:s=160x90:r=20:d=4[a];color=c=yellow:s=160x90:r=20:d=6[b];[a][b]concat=n=2:v=1:a=0"
    audio = (r"aevalsrc=0.08*sin(2*PI*400*t)+0.5*between(t\,2\,2.4)*sin(2*PI*3200*t)"
             r"+0.5*between(t\,6.5\,6.9)*sin(2*PI*3800*t):s=16000:d=10")
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i", video,
                    "-f", "lavfi", "-i", audio, "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-movflags", "+faststart", str(path)],
                   check=True, timeout=30)


def _server_url(process, logfile, timeout):
    deadline = time.monotonic() + timeout
    while process.poll() is None and time.monotonic() < deadline:
        match = re.search(r"Uvicorn running on (http://127\.0\.0\.1:\d+)", _log(logfile))
        if match:
            return match[1]
        time.sleep(.05)
    raise RuntimeError(f"Uvicorn did not start (exit={process.poll()})")


def _log(path):
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - 8000))
        return stream.read().decode("utf-8", errors="replace")


def _shutdown(process):
    try:
        if process.poll() is None:
            process.stdin.write(b"\n")
            process.stdin.flush()
        process.stdin.close()
    except BrokenPipeError:
        pass
    try:
        return process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.terminate()
        try:
            return process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            return process.wait(timeout=5)


def _terminal_event(client, run_id, timeout):
    deadline = time.monotonic() + timeout
    progress = -1
    with client.stream("GET", f"/api/analysis-runs/{run_id}/events-stream", timeout=timeout) as response:
        require(response.status_code == 200 and
                response.headers.get("content-type", "").startswith("text/event-stream"),
                "Analysis SSE endpoint did not return an event stream")
        for line in response.iter_lines():
            require(time.monotonic() <= deadline, "Analysis SSE timed out")
            if not line.startswith("data: "):
                continue
            event = json.loads(line[6:])
            require(progress <= event["progress"] <= 1, f"Unexpected SSE progress: {event}")
            progress = event["progress"]
            if event["status"] in ("failed", "completed"):
                require(event["status"] == "completed" and event["phase"] == "completed",
                        f"Analysis failed: {event}")
                return event
    raise RuntimeError("SSE closed before completed")


def _target_and_refine(client, video, timeout):
    match = _expect(client.post("/api/matches", json={
        "match_format": "5v5", "match_date": "2026-12-14", "event_name": "WO-024 按需搜哨",
        "home_team": "白队", "away_team": "黑队",
        "officials": {"CC": "冒烟主裁", "U1": "冒烟副裁一", "U2": "冒烟副裁二"},
    }), 201).json()
    match_url = f"/api/matches/{match['id']}"
    with video.open("rb") as stream:
        upload = _expect(client.post(match_url + "/media/upload",
                                     files={"file": (video.name, stream, "video/mp4")}), 201).json()
    media_url = f"/api/media/{upload['media']['id']}"
    events_url = media_url + "/whistle-events"
    require(upload.get("auto_run_id") is None and
            _expect(client.get(media_url + "/analysis-runs"), 200).json()["items"] == [] and
            _expect(client.get(events_url), 200).json()["items"] == [],
            "Default upload unexpectedly analyzed the full match")

    def search(center, label):
        found = _expect(client.post(media_url + "/targeted-whistle-search", json={
            "windows": [{"center_sec": center, "radius_sec": 1, "label": label}],
        }), 201).json()
        require(found["run"]["status"] == "completed" and found["run"]["run_type"] == "whistle"
                and found["searched_windows"] == [[center - 1, center + 1]]
                and len(found["items"]) == 1, f"Unexpected targeted search: {found}")
        event = found["items"][0]
        require(abs(event["whistle_time_sec"] - center) <= .3
                and event["evidence"]["memory_label"] == label
                and event["start_source"] == event["end_source"] == "fallback",
                f"Targeted search returned the wrong whistle: {event}")
        return event

    selected = search(6.5, "下半段哨声")
    require(_expect(client.get(events_url), 200).json()["items"] == [selected],
            "Targeted search persisted an event outside its memory window")
    untouched = search(2, "上半段哨声")
    require(_expect(client.get(match_url + "/clips"), 200).json()["items"] == [],
            "Targeted search created clips before refinement")
    run = _expect(client.post(media_url + "/refine-boundaries", json={
        "event_ids": [selected["id"]], "auto_clip": True,
    }), 202).json()
    result = _terminal_event(client, run["id"], timeout)
    require(result["progress"] == 1 and result["events_count"] == result["clips_count"] ==
            result["total_events"] == 1, f"Unexpected refinement counters: {result}")
    events = {row["id"]: row for row in _expect(client.get(events_url), 200).json()["items"]}
    edited = events[selected["id"]]
    require(set(events) == {selected["id"], untouched["id"]} and events[untouched["id"]] == untouched
            and edited["run_id"] == selected["run_id"] and edited["status"] == "clipped"
            and edited["start_source"] == "ai_possession"
            and abs(edited["suggested_start_sec"] - 4) <= .3
            and edited["end_source"] in ("ai_reporting", "fallback")
            and edited["suggested_start_sec"] < edited["whistle_time_sec"] < edited["suggested_end_sec"] <= 10.1,
            f"Unexpected refined event or unselected event changed: {events}")
    clips = _expect(client.get(match_url + "/clips"), 200).json()["items"]
    require(len(clips) == 1 and clips[0]["whistle_event_id"] == selected["id"] and
            clips[0]["status"] == "ready" and
            clips[0]["start_sec"] == edited["suggested_start_sec"] and
            clips[0]["end_sec"] == edited["suggested_end_sec"],
            f"Refinement did not clip just the selected whistle: {clips}")


def _recut_and_check_review(client, clip, review):
    url = f"/api/clips/{clip['id']}"
    revisions_url = url + "/review/revisions"
    history = _expect(client.get(revisions_url), 200).json()
    require(len(history["items"]) == 1, "Expected existing review revision before recut")
    before = _expect(client.get(clip["stream_url"]), 200).content
    start, end = clip["start_sec"] + .25, clip["end_sec"] - .25
    edited = _expect(client.patch(url + "/recut", json={"start_sec": start, "end_sec": end}), 200).json()
    after = _expect(client.get(edited["stream_url"]), 200).content
    require(edited["id"] == clip["id"] and edited["whistle_event_id"] == clip["whistle_event_id"]
            and edited["start_sec"] == start and edited["end_sec"] == end and edited["status"] == "ready"
            and before != after and b"ftyp" in after[:64]
            and edited["sha256"] == hashlib.sha256(after).hexdigest(),
            "In-place recut did not publish the new MP4")
    require(_expect(client.get(url + "/review"), 200).json() == review and
            _expect(client.get(revisions_url), 200).json() == history,
            "In-place recut changed the existing review, tags or revisions")
    return edited


def _batch_and_package(client, clips, review):
    ids = [clip["id"] for clip in clips]
    tag = _expect(client.post("/api/tags", json={
        "group_name": "冒烟自定义", "name": "教学包批量标签",
    }), 201).json()["id"]
    batch = _expect(client.post("/api/reviews/batch", json={
        "clip_ids": ids, "review_status": "flagged", "add_tag_ids": [tag],
    }), 200).json()
    require(batch == {"updated_count": 2, "clip_ids": ids}, f"Unexpected batch result: {batch}")
    reviews = {clip_id: _expect(client.get(f"/api/clips/{clip_id}/review"), 200).json() for clip_id in ids}
    first, second = (reviews[clip_id] for clip_id in ids)
    require(first["review_status"] == second["review_status"] == "flagged" and
            set(first["tag_ids"]) == {*review["tag_ids"], tag} and second["tag_ids"] == [tag] and
            all(first[key] == review[key] for key in ("summary", "call_result")) and
            (first["revision_count"], second["revision_count"]) == (2, 1),
            f"Batch review did not persist status, tags and revisions: {reviews}")
    response = _expect(client.get("/api/export/package", params={
        "match_id": clips[0]["match_id"], "review_status": "flagged", "tag_id": tag,
    }), 200)
    require(response.headers.get("content-type") == "application/zip", "Expected a ZIP teaching package")
    with ZipFile(io.BytesIO(response.content)) as archive:
        require(archive.testzip() is None, "Teaching ZIP failed CRC validation")
        rows = json.loads(archive.read("reviews.json"))
        require(len(rows) == 2 and {row["clip"]["id"] for row in rows} == set(ids),
                "ZIP JSON did not contain the two selected clips")
        names = set()
        streams = {clip["id"]: clip["stream_url"] for clip in clips}
        for row in rows:
            clip_id, name = row["clip"]["id"], row["clip_filename"]
            require(row["review"] == reviews[clip_id] and re.fullmatch(r"clips/[^/\\]+\.mp4", name)
                    and name not in names, f"Invalid packaged clip or review: {row}")
            names.add(name)
            content = archive.read(name)
            require(b"ftyp" in content[:64] and content == _expect(client.get(streams[clip_id]), 200).content,
                    f"Packaged MP4 differs from playback: {name}")
        csv_bytes = archive.read("reviews.csv")
        csv_rows = list(csv.DictReader(io.StringIO(csv_bytes.decode("utf-8-sig"))))
        readme = archive.read("README.txt").decode("utf-8")
        require(csv_bytes.startswith(b"\xef\xbb\xbf") and len(csv_rows) == 2
                and {row["clip_filename"] for row in csv_rows} == names
                and "匹配片段总数：2" in readme and "打包 MP4 数：2" in readme
                and set(archive.namelist()) == names | {"reviews.csv", "reviews.json", "README.txt"},
                "Teaching ZIP manifest, CSV or README is inconsistent")


def _maintenance(client, work, match_id):
    match = _expect(client.get(f"/api/matches/{match_id}"), 200).json()
    orphan = f"{match['storage_folder']}/片段/stray.mp4"
    fixture = work / "files" / orphan
    fixture.parent.mkdir(parents=True, exist_ok=True)
    size = fixture.write_bytes(b"orphan for E2E")
    storage = _expect(client.get("/api/system/storage-summary"), 200).json()
    categories = storage["categories"]
    require(storage["db_size_bytes"] > 0 and set(categories) == {"matches", "clips", "exports"}
            and categories["matches"] > 0 and categories["clips"] > size and categories["exports"] >= 0
            and storage["total_files_bytes"] == sum(categories.values())
            and any(row["match_id"] == match_id and row["total_bytes"] > 0 for row in storage["matches"]),
            f"Unexpected storage summary: {storage}")
    preview = _expect(client.get("/api/system/orphans"), 200).json()
    require(preview["total_bytes"] == size and preview["items"] == [
        {"relative_path": orphan, "size_bytes": size, "category": "clips"},
    ] and fixture.exists(), f"Unexpected orphan preview: {preview}")
    models = _expect(client.get("/api/system/models"), 200).json()["items"]
    require(len(models) >= 2 and {"frame_mn10.onnx", "ced_tiny.onnx"} <= {item["slot"] for item in models}
            and all(item["installed"] is False and item["has_meta"] is False for item in models),
            f"Isolated model inventory is invalid: {models}")


def _exercise(client, video, work, timeout):
    checks = []
    landing = _expect(client.get("/"), 200)
    require("text/html" in landing.headers.get("content-type", "") and
            re.search(r'<div\s+id=["\']root["\']', landing.text), "Built SPA root not found")
    require(_expect(client.get("/smoke/deep-link"), 200).content == landing.content,
            "SPA deep-link fallback differs from root")
    assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', landing.text)
    require(assets, "Built SPA does not reference static assets")
    for asset in assets:
        require("text/html" not in _expect(client.get(asset), 200).headers.get("content-type", ""),
                f"Asset returned HTML: {asset}")
    checks.append("spa_and_assets")

    health = _expect(client.get("/api/health"), 200).json()
    require(health["status"] == "ok" and health["db_ready"], "Service database is not ready")
    detectors = _expect(client.get("/api/detectors"), 200).json()
    detector_names = {item["name"] for group in detectors.values() for item in group}
    require({"baseline_narrowband", "video_motion_start", "fallback_window"} <= detector_names,
            "Required detectors are missing")
    defaults = _expect(client.get("/api/system/pipeline-defaults"), 200).json()
    require(defaults["resolved"]["whistle_detector"] == "baseline_narrowband" and
            defaults["resolved"]["possession_detector"] == "video_motion_start",
            "Isolated models directory did not select baseline detectors")
    checks.append("health_detectors_and_defaults")

    match = _expect(client.post("/api/matches", json={
        "match_format": "5v5", "match_date": "2026-12-14", "event_name": "WO-015 冒烟",
        "home_team": "红队", "away_team": "蓝队",
        "officials": {"CC": "冒烟主裁", "U1": "冒烟副裁一", "U2": "冒烟副裁二"},
    }), 201).json()
    require(match["match_format"] == "5v5" and set(match["officials"]) == {"CC", "U1", "U2"},
            "Match officials were not saved")
    match_id = match["id"]
    with video.open("rb") as stream:
        upload = _expect(client.post(f"/api/matches/{match_id}/media/upload",
                                     files={"file": (video.name, stream, "video/mp4")},
                                     data={"auto_process": "true", "auto_clip": "true"}), 201).json()
    require(upload.get("auto_run_id"), "Auto upload did not start an analysis run")
    checks.append("match_and_auto_upload")
    event = _terminal_event(client, upload["auto_run_id"], timeout)
    require(event["events_count"] == event["clips_count"] == 2 and event["progress"] == 1,
            f"Expected two whistles and two clips: {event}")
    media_id = upload["media"]["id"]
    events = sorted(_expect(client.get(f"/api/media/{media_id}/whistle-events"), 200).json()["items"],
                    key=lambda item: item["whistle_time_sec"])
    times = [e["whistle_time_sec"] for e in events]
    require(len(times) == 2 and all(abs(a - b) <= .3 for a, b in zip(times, (2, 6.5))),
            f"Unexpected whistle timestamps: {times}")
    require(events[0]["start_source"] == "fallback" and events[1]["start_source"] == "ai_possession"
            and abs(events[1]["suggested_start_sec"] - 4) <= .3,
            "Expected first-event fallback and a visual start near the 4-second cut")
    clips = _expect(client.get(f"/api/matches/{match_id}/clips"), 200).json()["items"]
    require(len(clips) == 2, "Expected two persisted clips")
    checks.append("analysis_and_clip_sse")

    for clip in clips:
        require(clip["status"] == "ready", "Clip is not ready")
        part = _expect(client.get(clip["stream_url"], headers={"Range": "bytes=0-63"}), 206)
        require(len(part.content) == 64 and b"ftyp" in part.content and
                part.headers.get("content-range", "").startswith("bytes 0-63/"),
                "Range did not return the requested MP4 bytes")
        image = _expect(client.get(clip["thumbnail_url"]), 200)
        require(image.headers.get("content-type", "").startswith("image/jpeg")
                and image.content.startswith(b"\xff\xd8") and image.content.endswith(b"\xff\xd9"),
                "Thumbnail is not a complete JPEG")
    checks.append("range_and_thumbnail")

    groups = _expect(client.get("/api/tags"), 200).json()["groups"]
    builtins = [[tag for tag in group["tags"] if tag["is_builtin"]] for group in groups]
    categories = [group for group in builtins if group]
    require(sorted(map(len, categories)) == [11, 18], "Expected builtin tag groups of 18 and 11")
    tags = [group[0]["id"] for group in categories]
    clip_id = clips[0]["id"]
    summary = "WO-015 双哨复盘核验"
    review_url = f"/api/clips/{clip_id}/review"
    review = _expect(client.put(review_url, json={
        "review_status": "reviewed", "call_result": "correct", "summary": summary, "tag_ids": tags,
    }), 200).json()
    persisted = _expect(client.get(review_url), 200).json()
    require(review == persisted and set(review["tag_ids"]) == set(tags) and
            review["revision_count"] == 1, "Review or revision was not persisted")
    checks.append("review_and_builtin_tags")

    search = _expect(client.get("/api/search/clips", params={"q": summary, "match_id": match_id}), 200).json()
    require(search["total"] == 1 and search["items"][0]["clip"]["id"] == clip_id,
            "Saved review could not be located")
    stats = _expect(client.get("/api/stats/overview"), 200).json()
    require((stats["match_count"], stats["clip_count"], stats["reviewed_clip_count"]) == (1, 2, 1),
            "Stats did not include the isolated workflow")
    exported = _expect(client.get("/api/export/reviews",
                                 params={"format": "csv", "match_id": match_id, "review_status": "reviewed"}), 200)
    rows = list(csv.DictReader(exported.content.decode("utf-8-sig").splitlines(keepends=True)))
    require("text/csv" in exported.headers.get("content-type", "") and len(rows) == 1
            and summary in rows[0].values(), "CSV did not contain the saved review")
    checks.append("search_stats_and_csv")

    directory = work / "backup"
    backup = _expect(client.post("/api/system/backup", json={"target_dir": str(directory)}), 200).json()
    saved = Path(backup["backup_db_path"]).resolve()
    require(saved.parent == directory and saved.is_file() and
            backup["integrity"] == backup["foreign_keys"] == "ok" and
            hashlib.sha256(saved.read_bytes()).hexdigest() == backup["sha256"], "Invalid backup artifact")
    with closing(sqlite3.connect(saved.as_uri() + "?mode=ro", uri=True)) as db:
        require(db.execute("PRAGMA integrity_check").fetchone() == ("ok",) and
                not db.execute("PRAGMA foreign_key_check").fetchall() and
                db.execute("SELECT count(*) FROM clips").fetchone() == (2,), "Backup content check failed")
    checks.append("backup")
    _target_and_refine(client, video, timeout)
    edited = _recut_and_check_review(client, clips[0], review)
    _batch_and_package(client, [edited, clips[1]], review)
    _maintenance(client, work, match_id)
    checks_v2 = ["targeted_whistle_search", "refine_boundaries_and_clip", "clip_recut_preserve_review",
                 "batch_review_and_zip_package", "maintenance_endpoints"]
    return {"checks": checks, "checks_v2": checks_v2, "whistle_times_sec": times, "clips_count": len(clips),
            "reviewed_clip_count": 1, "backup_sha256": backup["sha256"]}


def run_smoke(timeout=60.):
    import httpx

    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("--timeout must be finite and positive")
    if not (ROOT / "frontend" / "dist" / "index.html").is_file():
        raise RuntimeError("Missing frontend/dist/index.html. Build the SPA before running smoke.")
    with tempfile.TemporaryDirectory(prefix="referee-e2e-") as scratch:
        work = Path(scratch).resolve()
        video = work / "double-whistle.mp4"
        _make_video(video)
        logfile = work / "uvicorn.log"
        env = os.environ | {"DATA_DIR": str(work / "data"), "DB_PATH": str(work / "data/app.sqlite3"),
                            "FILES_DIR": str(work / "files"),
                            "REFEREE_MODELS_DIR": str(work / "models"), "PYTHONIOENCODING": "utf-8",
                            "PYTHONPATH": str(ROOT / "backend")}
        for key in ("DEFAULT_PRE_ROLL_SEC", "DEFAULT_POST_ROLL_SEC"):
            env.pop(key, None)
        with logfile.open("wb") as log:
            child = subprocess.Popen([sys.executable, "-B", "-c", SERVER_CODE, str(timeout)], cwd=work, env=env,
                                     stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT)
        try:
            url = _server_url(child, logfile, timeout)
            with httpx.Client(base_url=url, timeout=timeout, trust_env=False) as client:
                summary = _exercise(client, video, work, timeout)
        except (httpx.HTTPError, OSError, ValueError, RuntimeError, KeyError) as exc:
            raise RuntimeError(f"{exc}\nUvicorn log:\n{_log(logfile)}") from exc
        finally:
            exit_code = _shutdown(child)
        require(exit_code == 0, f"Uvicorn did not exit cleanly ({exit_code}):\n{_log(logfile)}")
    return summary | {"status": "passed", "uvicorn_pid": child.pid, "uvicorn_exit_code": exit_code,
                      "url": url, "workspace": str(work), "workspace_removed": not work.exists()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=float, default=60., help="Startup/request/SSE timeout in seconds")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(run_smoke(args.timeout), ensure_ascii=True, indent=2))
    except (ImportError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
