from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3

import pytest
from sqlalchemy import select

from app.db.backup import backup_database, restore_database
from app.db.base import Base
from app.db.session import create_db_engine


def snapshot(engine):
    with engine.connect() as connection:
        return {
            table.name: [dict(row._mapping) for row in connection.execute(select(table).order_by(*table.primary_key.columns))]
            for table in Base.metadata.sorted_tables
        }


@pytest.mark.parametrize("existing_empty_dir", [False, True])
def test_online_backup_and_restore_all_tables(client, app, settings, tmp_path, populated_graph, existing_empty_dir):
    expected = snapshot(app.state.engine)
    directory = tmp_path / "backup"
    if existing_empty_dir:
        directory.mkdir()
    assert Path(str(settings.db_path) + "-wal").exists()
    response = client.post("/api/system/backup", json={"target_dir": str(directory)})
    assert response.status_code == 200
    result = response.json()
    backup = Path(result["backup_db_path"])
    assert result["integrity"] == result["foreign_keys"] == "ok"
    assert result["sha256"] == hashlib.sha256(backup.read_bytes()).hexdigest()
    assert list(directory.iterdir()) == [backup]
    # Later writes must not leak into the already completed snapshot.
    assert client.post("/api/referees", json={"name": "备份后新增"}).status_code == 201
    target = tmp_path / "restored" / "app.sqlite3"
    assert restore_database(backup, target) == target
    engine = create_db_engine(target)
    try:
        assert snapshot(engine) == expected
        with engine.connect() as connection:
            assert connection.exec_driver_sql("PRAGMA integrity_check").all() == [("ok",)]
            assert connection.exec_driver_sql("PRAGMA foreign_key_check").all() == []
            assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
    finally:
        engine.dispose()


def test_backup_rejects_nonempty_target_without_overwrite(client, tmp_path):
    directory = tmp_path / "occupied"
    directory.mkdir()
    marker = directory / "keep.txt"
    marker.write_text("保留文件", encoding="utf-8")
    response = client.post("/api/system/backup", json={"target_dir": str(directory)})
    assert response.status_code == 400
    assert marker.read_text(encoding="utf-8") == "保留文件"
    assert list(directory.iterdir()) == [marker]
    assert client.post("/api/system/backup", json={"target_dir": str(marker)}).status_code == 400
    assert client.post("/api/system/backup", json={"target_dir": " "}).status_code == 422


def test_restore_refuses_existing_database_and_sidecars(client, settings, tmp_path):
    backup = backup_database(settings.db_path, tmp_path / "backup")["backup_db_path"]
    for suffix in ("", "-wal", "-shm"):
        target = tmp_path / ("occupied" + (suffix or "-db") + ".sqlite3")
        marker = Path(str(target) + suffix)
        marker.write_bytes(b"existing bytes")
        with pytest.raises(ValueError, match="拒绝覆盖"):
            restore_database(backup, target)
        assert marker.read_bytes() == b"existing bytes"


@pytest.mark.parametrize("kind", ["missing", "corrupt", "foreign_key_violation"])
def test_invalid_backup_is_rejected_before_restore(tmp_path, kind):
    source = tmp_path / "invalid.sqlite3"
    if kind == "corrupt":
        source.write_bytes(b"not a sqlite database")
    elif kind == "foreign_key_violation":
        with closing(sqlite3.connect(source)) as connection:
            connection.executescript(
                "CREATE TABLE parent (id INTEGER PRIMARY KEY);"
                "CREATE TABLE child (id INTEGER REFERENCES parent(id));"
                "INSERT INTO child VALUES (999);"
            )
            connection.commit()
    target = tmp_path / "restored.sqlite3"
    with pytest.raises((ValueError, sqlite3.DatabaseError)):
        restore_database(source, target)
    assert not target.exists()


def test_backup_path_cannot_overwrite_live_database(client, settings):
    before = settings.db_path.read_bytes()
    response = client.post("/api/system/backup", json={"target_dir": str(settings.db_path.parent)})
    assert response.status_code == 400
    assert settings.db_path.read_bytes() == before
    assert client.get("/api/health").status_code == 200
