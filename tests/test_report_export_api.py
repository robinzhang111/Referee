from base64 import b64decode
from html import escape
from urllib.parse import unquote

import pytest
from sqlalchemy import text

from app.db.models import Clip, MediaFile


JPEG = (
    "/9j/4AAQSkZJRgABAgAAAQABAAD//gAPTGF2YzYzLjEuMTAyAP/bAEMACAQEBAQEBQUFBQUFBgYGBgYGBgYGBg"
    "YGBgcHBwgICAcHBwYGBwcICAgICQkJCAgICAkJCgoKDAwLCw4ODhERFP/EAEwAAQEAAAAAAAAAAAAAAAAAAAAHAQEBA"
    "AAAAAAAAAAAAAAAAAAFBxABAAAAAAAAAAAAAAAAAAAAABEBAAAAAAAAAAAAAAAAAAAAAP/AABEIABAAEAMBIgAC"
    "EQADEQD/2gAMAwEAAhEDEQA/AI4Av4p//9k="
)
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/n1sAAAAASUVORK5CYII="
PAYLOAD = "<script>alert(1)</script>"


@pytest.fixture
def report_data(client, db_session, settings, match_payload):
    def create_match(**overrides):
        result = client.post("/api/matches", json=match_payload | overrides)
        assert result.status_code == 201, result.text
        return result.json()

    first = create_match(notes=PAYLOAD)
    second = create_match(match_date="2026-11-21", home_team="绿队", away_team="白队")
    tag = next(tag for group in client.get("/api/tags").json()["groups"] for tag in group["tags"])

    def add_clip(match, title, start, *, review=None, thumbnail=False):
        match_id = match["id"]
        relative = f"clips/{match_id}/report-thumb.jpg" if thumbnail else ""
        if relative:
            path = settings.files_dir / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b64decode(JPEG))
        media = MediaFile(match_id=match_id, media_type="video", original_name="源.mp4",
                          display_name="机位", relative_path=f"matches/{match_id}/{start}.mp4",
                          file_size=1, sha256=f"{round(start * 10):064x}")
        db_session.add(media)
        db_session.flush()
        clip = Clip(match_id=match_id, media_id=media.id, title=title,
                    start_sec=start, end_sec=start + 5, thumbnail_path=relative)
        db_session.add(clip)
        db_session.flush()
        clip_id = clip.id
        db_session.commit()
        if review is not None:
            result = client.put(f"/api/clips/{clip_id}/review", json=review)
            assert result.status_code == 200, result.text
        return clip_id

    reviewed = {"review_status": "reviewed", "call_result": "correct", "tag_ids": [tag["id"]]}
    add_clip(first, "后段未复盘片段", 90)
    early = add_clip(first, "首段吹罚片段", 61.2, thumbnail=True, review=reviewed | {
        "whistle_referee_id": first["officials"]["U1"]["referee_id"],
        "summary": PAYLOAD, "notes": f"{PAYLOAD}\n完整复盘笔记",
    })
    add_clip(first, "带标签疑难片段", 75, review=reviewed | {"review_status": "flagged", "call_result": "discuss"})
    add_clip(second, "跨场命中片段", 32, review=reviewed)
    add_clip(second, "已复盘无标签片段", 45, review=reviewed | {"tag_ids": []})
    return first, second, early, tag


def test_match_report_print_download_and_sorted_detail(client, report_data):
    first, _, _, tag = report_data
    url = f"/api/matches/{first['id']}/report"
    page = client.get(url, params={"download": 0})
    assert page.status_code == 200
    assert page.headers["content-type"] == "text/html; charset=utf-8"
    assert page.headers["content-disposition"].startswith("inline;")
    for expected in (
        "红队 VS 蓝队", "市级联赛", "2026-11-20 19:30", "5v5", "78:72", "18:21", "T1",
        "CC 张三", "U1 李四", "U2 王五", "吹哨裁判 李四", "特殊情况", "完整复盘笔记",
        "01:01.2 – 01:06.2", "时长 5.0 秒", "正确 1", "待讨论 1",
        "<strong>3</strong>片段总数", "<strong>1</strong>已复盘数", "<strong>1</strong>疑难标星数",
        f"{tag['name']} × 2", f"data:image/jpeg;base64,{JPEG}",
        "@media print", "break-inside: avoid", 'class="toolbar no-print"', "window.print()",
    ):
        assert expected in page.text
    assert page.text.index("首段吹罚片段") < page.text.index("带标签疑难片段") < page.text.index("后段未复盘片段")
    assert client.get(url).headers["content-disposition"].startswith("inline;")
    attachment = client.get(url, params={"download": 1})
    assert attachment.status_code == 200
    assert attachment.headers["content-disposition"].startswith("attachment;")
    assert unquote(attachment.headers["content-disposition"].split("filename*=UTF-8''")[1]) == (
        "2026-11-20_市级联赛_红队VS蓝队_复盘报告.html"
    )
    assert client.get("/api/matches/missing/report").status_code == 404


def test_report_escapes_user_text_and_filters(client, report_data):
    first, _, _, _ = report_data
    match_page = client.get(f"/api/matches/{first['id']}/report")
    assert match_page.text.count(escape(PAYLOAD)) == 3
    assert "<script" not in match_page.text
    injection = f'"><img src=x onerror="alert(9)">{PAYLOAD}'
    export = client.get("/api/export/report", params={"q": injection})
    assert export.status_code == 200
    assert escape(injection) in export.text
    assert injection not in export.text and "<script" not in export.text
    assert "暂无符合条件的复盘片段" in export.text


def test_report_accepts_legacy_and_keyframe_tables(client, db_session, settings, report_data):
    first, _, clip_id, _ = report_data
    url = f"/api/matches/{first['id']}/report"
    db_session.execute(text("DROP TABLE IF EXISTS clip_keyframes"))
    db_session.commit()
    legacy = client.get(url)
    assert legacy.status_code == 200 and "标注关键帧" not in legacy.text

    db_session.execute(text("""
        CREATE TABLE clip_keyframes (
            id TEXT PRIMARY KEY, clip_id TEXT NOT NULL, frame_sec FLOAT NOT NULL,
            relative_path TEXT NOT NULL, caption TEXT NOT NULL, created_at DATETIME NOT NULL
        )
    """))
    relative = f"clips/{first['id']}/marked.png"
    (settings.files_dir / relative).write_bytes(b64decode(PNG))
    outside = settings.data_dir / "outside.png"
    outside.write_bytes(b64decode(PNG))
    db_session.execute(text("""
        INSERT INTO clip_keyframes VALUES (:id, :clip_id, :frame, :path, :caption, CURRENT_TIMESTAMP)
    """), [
        {"id": "included", "clip_id": clip_id, "frame": 3.42, "path": relative, "caption": f"左手拉拽 {PAYLOAD}"},
        {"id": "outside", "clip_id": clip_id, "frame": 7, "path": "../outside.png", "caption": "目录外图像"},
        {"id": "missing", "clip_id": clip_id, "frame": 8, "path": "missing.png", "caption": "缺失图像"},
    ])
    db_session.commit()
    for path in (url, "/api/export/report"):
        page = client.get(path)
        assert page.status_code == 200
        assert page.text.count(f"data:image/png;base64,{PNG}") == 1
        assert f"00:03.4 · 左手拉拽 {escape(PAYLOAD)}" in page.text
        assert all(value not in page.text for value in ("<script", "目录外图像", "缺失图像"))


def test_cross_match_report_reuses_search_filters(client, report_data):
    first, _, _, tag = report_data
    filters = {"tag_id": tag["id"], "review_status": "reviewed", "call_result": "correct",
               "start_source": "manual", "group_name": tag["group_name"]}
    response = client.get("/api/export/report", params=filters | {"download": 1})
    assert response.status_code == 200
    assert response.headers["content-disposition"].startswith("attachment;")
    assert "跨场执裁复盘报告.html" in unquote(response.headers["content-disposition"])
    assert "筛选条件" in response.text and "跨场判例汇编" in response.text
    assert response.text.count('<article class="clip">') == 2
    for value in ("首段吹罚片段", "跨场命中片段", "2026-11-20 · 市级联赛 · 红队 VS 蓝队",
                  "2026-11-21 · 市级联赛 · 绿队 VS 白队", tag["name"], tag["group_name"]):
        assert value in response.text
    for excluded in ("带标签疑难片段", "已复盘无标签片段", "后段未复盘片段"):
        assert excluded not in response.text
    selected = client.get("/api/export/report", params=filters | {
        "match_id": first["id"], "referee_id": first["officials"]["U1"]["referee_id"], "q": "首段",
    })
    assert selected.status_code == 200 and selected.headers["content-disposition"].startswith("inline;")
    assert selected.text.count('<article class="clip">') == 1 and "首段吹罚片段" in selected.text
    assert client.get("/api/export/report?review_status=invalid").status_code == 422
