from datetime import datetime, timezone
from pathlib import Path
import re
import subprocess
import sys

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
import pytest
from sqlalchemy import func, inspect, select, text, update
from sqlalchemy.exc import IntegrityError

from app.config import Settings
from app.db.base import Base
from app.db.models import (
    AnalysisRun, Clip, ClipTag, Match, MatchReferee, MediaFile, Referee, Review,
    ReviewRevision, Tag, WhistleEvent,
)
from app.db.seed import seed_builtin_tags
from app.db.session import create_db_engine
from app.main import create_app
from fastapi.testclient import TestClient


EXPECTED_TABLES = {
    "matches", "referees", "match_referees", "media_files", "analysis_runs", "whistle_events",
    "clips", "clip_keyframes", "reviews", "tags", "clip_tags", "review_revisions",
}
EXPECTED_TAGS = {
    "犯规": [
        "拉人", "阻挡", "非法掩护", "推人", "用手推挡", "非法用手", "对手的非法接触", "勾人",
        "侵犯圆柱体", "挥肘", "击头", "双方犯规", "技术犯规", "破坏性犯规", "恶意犯规",
        "取消比赛资格犯规", "骗取犯规", "延误比赛",
    ],
    "违例": [
        "带球走", "二次运球", "携带球", "三秒", "五秒", "八秒", "进攻时间违例",
        "球回后场", "脚踢球", "干涉得分", "干扰得分",
    ],
}
BACKEND = Path(__file__).resolve().parents[1] / "backend"


def test_alembic_empty_database_upgrade(tmp_path, monkeypatch):
    database = tmp_path / "new" / "empty.sqlite3"
    monkeypatch.setenv("DB_PATH", str(database))
    assert not database.exists()
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    engine = create_db_engine(database)
    try:
        assert set(inspect(engine).get_table_names()) == EXPECTED_TABLES | {"alembic_version"}
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0006"
            assert connection.scalar(text("PRAGMA foreign_keys")) == 1
            assert connection.scalar(text("PRAGMA journal_mode")) == "wal"
            assert connection.execute(text("PRAGMA foreign_key_check")).all() == []
            assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []
            with pytest.raises(IntegrityError, match="FOREIGN KEY"):
                connection.execute(text("INSERT INTO clip_tags (clip_id, tag_id) VALUES ('missing', 'missing')"))
            connection.rollback()
    finally:
        engine.dispose()


def test_alembic_downgrade_and_reupgrade(tmp_path, monkeypatch):
    database = tmp_path / "migration.sqlite3"
    monkeypatch.setenv("DB_PATH", str(database))
    config = Config(str(BACKEND / "alembic.ini"))
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    engine = create_db_engine(database)
    try:
        assert inspect(engine).get_table_names() == ["alembic_version"]
        command.upgrade(config, "head")
        assert set(inspect(engine).get_table_names()) == EXPECTED_TABLES | {"alembic_version"}
    finally:
        engine.dispose()


def test_health_and_settings_environment(client, settings, tmp_path, monkeypatch):
    assert client.get("/api/health").json() == {"status": "ok", "db_ready": True, "version": "0.1.0"}
    assert settings.data_dir == tmp_path / "data"
    assert settings.db_path == tmp_path / "data" / "app.sqlite3"
    monkeypatch.delenv("DB_PATH")
    monkeypatch.setenv("DEFAULT_PRE_ROLL_SEC", "10.5")
    monkeypatch.setenv("DEFAULT_POST_ROLL_SEC", "4.5")
    derived = Settings()
    assert derived.db_path == settings.db_path
    assert (derived.default_pre_roll_sec, derived.default_post_roll_sec) == (10.5, 4.5)


def test_files_dir_default_is_independent_of_data_dir(tmp_path, monkeypatch):
    monkeypatch.delenv("FILES_DIR")
    env_settings = Settings()
    assert env_settings.data_dir == tmp_path / "data"
    assert env_settings.files_dir == Path(__file__).resolve().parents[1] / "比赛数据"
    assert Settings(data_dir=tmp_path / "explicit").files_dir == tmp_path / "explicit" / "files"


def test_seed_exact_names_order_and_idempotency(db_session):
    before = {tag.id for tag in db_session.scalars(select(Tag))}
    seed_builtin_tags(db_session)
    seed_builtin_tags(db_session)
    db_session.commit()
    assert db_session.scalar(select(func.count()).select_from(Tag)) == 29
    assert {tag.id for tag in db_session.scalars(select(Tag))} == before
    for group, names in EXPECTED_TAGS.items():
        tags = db_session.scalars(select(Tag).where(Tag.group_name == group).order_by(Tag.sort_order)).all()
        assert [tag.name for tag in tags] == names
        assert [tag.sort_order for tag in tags] == list(range(1, len(names) + 1))
        assert all(tag.is_builtin and re.fullmatch(r"[0-9a-f]{32}", tag.id) for tag in tags)


def test_restart_preserves_seed_and_user_data(settings):
    with TestClient(create_app(settings)) as first:
        created = first.post("/api/tags", json={"group_name": "自定义", "name": "用户标签"}).json()
    with TestClient(create_app(settings)) as restarted:
        tags = [tag for group in restarted.get("/api/tags").json()["groups"] for tag in group["tags"]]
        assert len(tags) == 30
        assert created in tags


@pytest.mark.parametrize("model,field", [
    (Match, "match_format"), (MatchReferee, "role"), (MediaFile, "media_type"),
    (AnalysisRun, "run_type"), (AnalysisRun, "status"), (WhistleEvent, "source"),
    (WhistleEvent, "start_source"), (WhistleEvent, "status"), (Clip, "status"),
    (Review, "review_status"), (Review, "call_result"),
])
def test_all_enum_checks(db_session, populated_graph, model, field):
    with pytest.raises(IntegrityError, match="CHECK constraint"):
        db_session.execute(update(model).values({field: "invalid"}))
    db_session.rollback()


@pytest.mark.parametrize("kind", ["referee", "role", "media_hash", "media_path", "review", "tag", "clip_tag", "revision"])
def test_unique_constraints(db_session, populated_graph, kind):
    graph = populated_graph
    duplicate = {
        "referee": lambda: Referee(name=graph["referee"].name),
        "role": lambda: MatchReferee(match_id=graph["match"].id, role="CC", referee_id=graph["referee"].id),
        "media_hash": lambda: MediaFile(
            match_id=graph["match"].id, media_type="video", original_name="other.mp4", display_name="other",
            relative_path="media/other.mp4", file_size=1, sha256=graph["media"].sha256,
        ),
        "media_path": lambda: MediaFile(
            match_id=graph["match"].id, media_type="video", original_name="other.mp4", display_name="other",
            relative_path=graph["media"].relative_path, file_size=1, sha256="b" * 64,
        ),
        "review": lambda: Review(clip_id=graph["clips"][0].id),
        "tag": lambda: Tag(group_name="自定义", name="关键回合"),
        "clip_tag": lambda: ClipTag(clip_id=graph["clips"][0].id, tag_id=graph["tag"].id),
        "revision": lambda: ReviewRevision(review_id=graph["reviews"][0].id, version=1, snapshot_json="{}"),
    }[kind]()
    db_session.add(duplicate)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_foreign_key_restrict_and_set_null(db_session, populated_graph):
    graph = populated_graph
    db_session.delete(graph["referee"])
    with pytest.raises(IntegrityError, match="FOREIGN KEY"):
        db_session.flush()
    db_session.rollback()
    db_session.delete(db_session.get(WhistleEvent, graph["events"][0].id))
    db_session.commit()
    db_session.expire_all()
    assert db_session.get(Clip, graph["clips"][0].id).whistle_event_id is None
    assignment = db_session.get(MatchReferee, (graph["match"].id, "CC"))
    db_session.delete(assignment)
    db_session.flush()
    db_session.delete(db_session.get(Referee, graph["referee"].id))
    db_session.commit()
    db_session.expire_all()
    assert all(review.whistle_referee_id is None for review in db_session.scalars(select(Review)))


def test_revision_autoincrement_and_utc_storage(db_session, populated_graph):
    graph = populated_graph
    previous_id = graph["revision"].id
    db_session.delete(graph["revision"])
    db_session.flush()
    revision = ReviewRevision(review_id=graph["reviews"][0].id, version=2, snapshot_json="{}")
    db_session.add(revision)
    db_session.commit()
    assert revision.id > previous_id
    assert graph["match"].created_at.tzinfo == timezone.utc
    stored = db_session.scalar(text("SELECT created_at FROM matches LIMIT 1"))
    assert "T" in stored and datetime.fromisoformat(stored).utcoffset().total_seconds() == 0
