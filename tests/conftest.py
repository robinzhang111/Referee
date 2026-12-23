import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.models import (
    AnalysisRun, Clip, ClipTag, Match, MatchReferee, MediaFile, Referee, Review,
    ReviewRevision, Tag, WhistleEvent,
)
from app.main import create_app


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "data" / "files"))
    monkeypatch.setenv("DB_PATH", str(tmp_path / "data" / "app.sqlite3"))


@pytest.fixture
def settings(isolated_environment):
    return Settings()


@pytest.fixture
def app(settings):
    return create_app(settings)


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def db_session(client, app):
    with app.state.session_factory() as db:
        yield db


@pytest.fixture
def match_payload():
    return {
        "match_format": "5v5", "match_date": "2026-11-20", "match_time": "19:30",
        "event_name": "市级联赛", "group_name": "男子甲组", "game_number": "G12",
        "home_team": "红队", "away_team": "蓝队", "score": "78:72", "winner": "红队",
        "foul_counts": "18:21", "tdu_notes": "T1", "special_incidents": "无",
        "notes": "测试比赛", "officials": {"CC": "张三", "U1": "李四", "U2": "王五"},
    }


@pytest.fixture
def populated_graph(db_session):
    db = db_session
    match = Match(match_format="5v5", match_date="2026-11-20", home_team="红队", away_team="蓝队")
    referee = Referee(name="张三", level="国家级", notes="测试档案")
    tag = Tag(group_name="自定义", name="关键回合")
    db.add_all([match, referee, tag])
    db.flush()
    assignment = MatchReferee(match_id=match.id, role="CC", referee_id=referee.id)
    media = MediaFile(
        match_id=match.id, media_type="video", original_name="原始.mp4", display_name="主机位",
        relative_path="media/test.mp4", file_size=1234, sha256="a" * 64,
        duration_sec=200.0, fps=25.0, width=1920, height=1080, has_audio=True,
    )
    db.add_all([assignment, media])
    db.flush()
    runs = [
        AnalysisRun(media_id=media.id, run_type="full", detector_name=name, detector_version="1.0")
        for name in ("baseline_narrowband", "another_detector")
    ]
    db.add_all(runs)
    db.flush()
    events = [
        WhistleEvent(
            run_id=run_id, media_id=media.id, source=source, whistle_time_sec=20.0,
            suggested_start_sec=8.0, start_source=start_source, suggested_end_sec=23.0,
        )
        for run_id, source, start_source in ((runs[0].id, "auto", "fallback"), (None, "manual", "manual"))
    ]
    db.add_all(events)
    db.flush()
    clips = [
        Clip(match_id=match.id, media_id=media.id, whistle_event_id=event_id, start_sec=8, end_sec=23)
        for event_id in (events[0].id, events[1].id, None)
    ]
    db.add_all(clips)
    db.flush()
    reviews = [
        Review(clip_id=clip.id, review_status=status, whistle_referee_id=referee.id, summary="复盘摘要")
        for clip, status in zip(clips, ("reviewed", "unreviewed", "flagged"))
    ]
    db.add_all(reviews)
    db.add(ClipTag(clip_id=clips[0].id, tag_id=tag.id))
    db.flush()
    revision = ReviewRevision(review_id=reviews[0].id, version=1, snapshot_json='{"summary":"复盘摘要"}')
    db.add(revision)
    db.commit()
    return {
        "match": match, "referee": referee, "tag": tag, "media": media, "runs": runs,
        "events": events, "clips": clips, "reviews": reviews, "revision": revision,
    }
