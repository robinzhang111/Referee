"""Standard-library, isolated WO-008A contract tests; also collected by pytest."""

from contextlib import closing
import hashlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "import_legacy_library.py"
SPEC = importlib.util.spec_from_file_location("legacy_import", SCRIPT)
importer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(importer)

# Independent V3 fixture, never imported from or run against the historical app.
LEGACY_DDL = """
PRAGMA application_id = 1296845122;
PRAGMA user_version = 3;
CREATE TABLE matches (
    match_id TEXT PRIMARY KEY, match_date TEXT NOT NULL, event TEXT NOT NULL,
    home TEXT NOT NULL, away TEXT NOT NULL, group_name TEXT NOT NULL,
    match_format TEXT NOT NULL DEFAULT '5v5' CHECK(match_format IN ('5v5','3v3')),
    match_time TEXT NOT NULL DEFAULT '', game_number TEXT NOT NULL DEFAULT '',
    score TEXT NOT NULL DEFAULT '', winner TEXT NOT NULL DEFAULT '',
    cc TEXT NOT NULL DEFAULT '', u1 TEXT NOT NULL DEFAULT '', u2 TEXT NOT NULL DEFAULT '',
    foul_counts TEXT NOT NULL DEFAULT '', tdu TEXT NOT NULL DEFAULT '',
    special_incidents TEXT NOT NULL DEFAULT '', venue TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '', round_name TEXT NOT NULL DEFAULT '',
    officials TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE media_items (
    media_id TEXT PRIMARY KEY, match_id TEXT NOT NULL REFERENCES matches(match_id),
    media_type TEXT NOT NULL, original_name TEXT NOT NULL, display_name TEXT NOT NULL,
    relative_path TEXT NOT NULL UNIQUE, file_size INTEGER NOT NULL, sha256 TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '', camera TEXT NOT NULL DEFAULT '',
    period TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', imported_at TEXT NOT NULL,
    UNIQUE(match_id, sha256)
);
"""

# All 11 tables from WO-001 section 4. No dependency on concurrent backend work.
TARGET_DDL = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
CREATE TABLE matches (
    id TEXT PRIMARY KEY, match_format TEXT NOT NULL DEFAULT '5v5' CHECK(match_format IN ('5v5','3v3')),
    match_date TEXT NOT NULL, match_time TEXT NOT NULL DEFAULT '', event_name TEXT NOT NULL DEFAULT '',
    group_name TEXT NOT NULL DEFAULT '', game_number TEXT NOT NULL DEFAULT '', home_team TEXT NOT NULL,
    away_team TEXT NOT NULL, score TEXT NOT NULL DEFAULT '', winner TEXT NOT NULL DEFAULT '',
    foul_counts TEXT NOT NULL DEFAULT '', tdu_notes TEXT NOT NULL DEFAULT '',
    special_incidents TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
    created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL
);
CREATE TABLE referees (
    id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, level TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '', created_at DATETIME NOT NULL
);
CREATE TABLE match_referees (
    match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    referee_id TEXT NOT NULL REFERENCES referees(id) ON DELETE RESTRICT,
    role TEXT NOT NULL CHECK(role IN ('CC','U1','U2')), PRIMARY KEY(match_id, role)
);
CREATE TABLE media_files (
    id TEXT PRIMARY KEY, match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    media_type TEXT NOT NULL CHECK(media_type IN ('video','audio','scoresheet','doc')),
    original_name TEXT NOT NULL, display_name TEXT NOT NULL, relative_path TEXT NOT NULL UNIQUE, file_size INTEGER NOT NULL,
    sha256 TEXT NOT NULL, duration_sec FLOAT, fps FLOAT, width INTEGER, height INTEGER,
    has_audio BOOLEAN NOT NULL DEFAULT 0, waveform_path TEXT, camera_label TEXT NOT NULL DEFAULT '',
    period_label TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', imported_at DATETIME NOT NULL,
    UNIQUE(match_id, sha256)
);
CREATE TABLE analysis_runs (
    id TEXT PRIMARY KEY, media_id TEXT NOT NULL REFERENCES media_files(id) ON DELETE CASCADE,
    run_type TEXT NOT NULL CHECK(run_type IN ('whistle','possession','full')), detector_name TEXT NOT NULL,
    detector_version TEXT NOT NULL, params_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','completed','failed')),
    progress FLOAT NOT NULL DEFAULT 0.0, error_message TEXT NOT NULL DEFAULT '',
    created_at DATETIME NOT NULL, started_at DATETIME, finished_at DATETIME
);
CREATE TABLE whistle_events (
    id TEXT PRIMARY KEY, run_id TEXT REFERENCES analysis_runs(id) ON DELETE CASCADE,
    media_id TEXT NOT NULL REFERENCES media_files(id) ON DELETE CASCADE, source TEXT NOT NULL CHECK(source IN ('auto','manual')),
    whistle_time_sec FLOAT NOT NULL, confidence FLOAT, suggested_start_sec FLOAT NOT NULL,
    start_source TEXT NOT NULL CHECK(start_source IN ('ai_possession','fallback','manual')),
    suggested_end_sec FLOAT NOT NULL, end_offset_sec FLOAT NOT NULL DEFAULT 3.0,
    status TEXT NOT NULL CHECK(status IN ('pending','confirmed','clipped','dismissed')),
    evidence_json TEXT NOT NULL DEFAULT '{}', created_at DATETIME NOT NULL
);
CREATE TABLE clips (
    id TEXT PRIMARY KEY, match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    media_id TEXT NOT NULL REFERENCES media_files(id) ON DELETE CASCADE,
    whistle_event_id TEXT REFERENCES whistle_events(id) ON DELETE SET NULL,
    title TEXT NOT NULL DEFAULT '', start_sec FLOAT NOT NULL, end_sec FLOAT NOT NULL,
    relative_path TEXT NOT NULL DEFAULT '', thumbnail_path TEXT NOT NULL DEFAULT '',
    sha256 TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','ready','failed')), created_at DATETIME NOT NULL
);
CREATE TABLE reviews (
    id TEXT PRIMARY KEY, clip_id TEXT NOT NULL UNIQUE REFERENCES clips(id) ON DELETE CASCADE,
    review_status TEXT NOT NULL DEFAULT 'unreviewed' CHECK(review_status IN ('unreviewed','reviewed','flagged')),
    call_result TEXT NOT NULL DEFAULT '' CHECK(call_result IN ('','correct','missed','incorrect','discuss')),
    whistle_referee_id TEXT REFERENCES referees(id) ON DELETE SET NULL,
    summary TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL
);
CREATE TABLE tags (
    id TEXT PRIMARY KEY, group_name TEXT NOT NULL, name TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0, is_builtin BOOLEAN NOT NULL DEFAULT 0, UNIQUE(group_name, name)
);
CREATE TABLE clip_tags (
    clip_id TEXT NOT NULL REFERENCES clips(id) ON DELETE CASCADE,
    tag_id TEXT NOT NULL REFERENCES tags(id) ON DELETE CASCADE, PRIMARY KEY(clip_id, tag_id)
);
CREATE TABLE review_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, review_id TEXT NOT NULL REFERENCES reviews(id) ON DELETE CASCADE,
    version INTEGER NOT NULL, snapshot_json TEXT NOT NULL, created_at DATETIME NOT NULL, UNIQUE(review_id, version)
);
"""


def snapshot(root):
    return {str(path.relative_to(root)): (path.stat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
            for path in root.rglob("*")}


class LegacyImportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory(prefix="wo008a-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.legacy = self.root / "legacy"
        self.legacy.mkdir()
        self.legacy_db = self.legacy / "library.sqlite3"
        self.target_db = self.root / "app.sqlite3"
        self.files = self.root / "files"
        self.match5, self.match3 = "1" * 32, "2" * 32
        self.media_ids = [f"{i:032x}" for i in range(10, 15)]
        stamp = "2026-11-30T19:00:00+08:00"
        with closing(sqlite3.connect(self.legacy_db)) as db, db:
            db.executescript(LEGACY_DDL)
            for match_id, kind in ((self.match5, "5v5"), (self.match3, "3v3")):
                db.execute("""INSERT INTO matches (
                    match_id, match_date, event, home, away, group_name, match_format,
                    match_time, game_number, score, winner, cc, u1, u2, foul_counts, tdu,
                    special_incidents, venue, notes, round_name, officials, created_at, updated_at
                ) VALUES (?, '2026-11-30', '市联赛', '红队', '蓝队', '男子组', ?,
                    '19:00', 'G12', '78:72', '红队', ' 张三 ', '李四', ?, '18:21', 'T1 D0 U0',
                    '设备暂停', '体育馆', '原备注 体育馆', '半决赛', '旧执裁组', ?, ?)""",
                           (match_id, kind, "王五" if kind == "5v5" else "不应迁入", stamp, stamp))
            for index, (kind, name) in enumerate((
                ("video", "视频1.mp4"), ("image", "比赛记录表.png"), ("record_sheet", "sheet.jpg"),
                ("audio", "解说.wav"), ("document", "材料.pdf"),
            )):
                match_id = self.match5 if index < 3 else self.match3
                relative = Path("media") / match_id / name
                path = self.legacy / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                data = f"fixture-media-{index}".encode()
                path.write_bytes(data)
                db.execute("""INSERT INTO media_items (
                    media_id, match_id, media_type, original_name, display_name, relative_path,
                    file_size, sha256, source, camera, period, notes, imported_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '摄像机', '全景', 'Q1', '原素材备注', ?)""",
                           (self.media_ids[index], match_id, kind, name, name, relative.as_posix(),
                            len(data), hashlib.sha256(data).hexdigest(), stamp))
        with closing(sqlite3.connect(self.target_db)) as db:
            db.executescript(TARGET_DDL)

    def run_import(self, **kwargs):
        return importer.import_library(self.legacy, self.target_db, self.files, **kwargs)

    def rows(self, sql, parameters=(), database=None):
        with closing(sqlite3.connect(database or self.target_db)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(sql, parameters)]

    def change_legacy(self, sql, parameters=()):
        with closing(sqlite3.connect(self.legacy_db)) as db, db:
            db.execute(sql, parameters)

    def cli(self, *extra):
        return subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(SCRIPT), "--legacy-dir", str(self.legacy),
             "--target-db", str(self.target_db), "--target-files-dir", str(self.files), *map(str, extra)],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )

    def test_dry_run_existing_target_writes_no_bytes(self):
        before = snapshot(self.root)
        result = self.run_import(dry_run=True)
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual([result[key]["pending"] for key in ("matches", "referees", "media_files")], [2, 3, 5])
        self.assertFalse(result["errors"])
        self.assertEqual(len(result["warnings"]), 1)

    def test_dry_run_missing_target_and_json_report(self):
        self.target_db.unlink()
        report_path = self.root / "reports" / "dry.json"
        result = self.cli("--dry-run", "--json-report", report_path)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report, json.loads(report_path.read_text(encoding="utf-8")))
        self.assertEqual(report["media_files"]["pending"], 5)
        self.assertFalse(self.target_db.exists())
        self.assertFalse(self.files.exists())

    def test_import_maps_fields_referees_media_and_keeps_legacy_readonly(self):
        before = snapshot(self.legacy)
        result = self.run_import()
        self.assertEqual(snapshot(self.legacy), before)
        self.assertFalse(result["errors"])
        self.assertEqual([result[key]["imported"] for key in ("matches", "referees", "media_files")], [2, 3, 5])
        match = self.rows("SELECT * FROM matches WHERE id=?", (self.match5,))[0]
        self.assertEqual((match["event_name"], match["home_team"], match["away_team"], match["tdu_notes"]),
                         ("市联赛", "红队", "蓝队", "T1 D0 U0"))
        for key, value in {"match_format": "5v5", "match_time": "19:00", "group_name": "男子组",
                           "game_number": "G12", "score": "78:72", "winner": "红队", "foul_counts": "18:21",
                           "special_incidents": "设备暂停", "match_date": "2026-11-30"}.items():
            self.assertEqual(match[key], value)
        self.assertEqual(match["notes"], "原备注 体育馆\n轮次：半决赛\n旧执裁信息：旧执裁组")
        self.assertEqual(match["created_at"], "2026-11-30T11:00:00+00:00")
        officials = self.rows("""SELECT mr.match_id, mr.role, r.name FROM match_referees mr
                                  JOIN referees r ON r.id=mr.referee_id ORDER BY mr.match_id, mr.role""")
        self.assertEqual([(r["role"], r["name"]) for r in officials],
                         [("CC", "张三"), ("U1", "李四"), ("U2", "王五"), ("CC", "张三"), ("U1", "李四")])
        source_rows = self.rows("SELECT * FROM media_items ORDER BY media_id", database=self.legacy_db)
        imported = self.rows("SELECT * FROM media_files ORDER BY id")
        self.assertEqual([r["media_type"] for r in imported], ["video", "scoresheet", "scoresheet", "audio", "doc"])
        for source, destination in zip(source_rows, imported):
            self.assertEqual(destination["id"], source["media_id"])
            self.assertEqual(destination["relative_path"], f"matches/{source['match_id']}/{Path(source['relative_path']).name}")
            self.assertEqual(importer.fingerprint(self.files / destination["relative_path"]),
                             (source["file_size"], source["sha256"]))
            self.assertEqual((destination["camera_label"], destination["period_label"], destination["notes"]),
                             ("全景", "Q1", "原素材备注\n来源：摄像机"))
            self.assertIsNone(destination["duration_sec"])
            self.assertEqual(destination["has_audio"], 0)
        self.assertEqual(self.rows("PRAGMA integrity_check"), [{"integrity_check": "ok"}])
        self.assertEqual(self.rows("PRAGMA foreign_key_check"), [])
        self.assertEqual(len(self.rows("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")), 11)

    def test_rerun_is_idempotent_and_readonly_to_both_libraries(self):
        self.run_import()
        before = snapshot(self.root)
        dry = self.run_import(dry_run=True)
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(dry["media_files"]["pending"], 0)
        result = self.run_import()
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual([result[key]["skipped"] for key in ("matches", "referees", "media_files")], [2, 3, 5])
        self.assertEqual([result[key]["imported"] for key in ("matches", "referees", "media_files")], [0, 0, 0])

    def test_missing_and_corrupt_media_do_not_block_valid_files(self):
        rows = self.rows("SELECT relative_path FROM media_items ORDER BY media_id", database=self.legacy_db)
        (self.legacy / rows[0]["relative_path"]).write_bytes(b"corrupt")
        (self.legacy / rows[1]["relative_path"]).unlink()
        before = snapshot(self.legacy)
        targets_before = snapshot(self.root)
        dry = self.run_import(dry_run=True)
        self.assertEqual((dry["media_files"]["pending"], dry["media_files"]["failed"]), (3, 2))
        self.assertEqual(snapshot(self.root), targets_before)
        result = self.cli()
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual((report["media_files"]["imported"], report["media_files"]["failed"]), (3, 2))
        self.assertEqual({r["id"] for r in self.rows("SELECT id FROM media_files")}, set(self.media_ids[2:]))
        self.assertEqual(snapshot(self.legacy), before)

    def test_existing_name_is_reused_and_existing_matches_are_not_updated(self):
        referee_id = "a" * 32
        with closing(sqlite3.connect(self.target_db)) as db, db:
            db.execute("INSERT INTO referees(id,name,created_at) VALUES (?, '张三', '2026-01-01T00:00:00+00:00')", (referee_id,))
        result = self.run_import()
        self.assertEqual(result["referees"]["imported"], 2)
        self.assertEqual(result["referees"]["skipped"], 1)
        self.assertEqual(self.rows("SELECT referee_id FROM match_referees WHERE role='CC'"),
                         [{"referee_id": referee_id}] * 2)
        self.change_legacy("UPDATE matches SET event='改名'")
        self.run_import()
        self.assertEqual([r["event_name"] for r in self.rows("SELECT event_name FROM matches")], ["市联赛"] * 2)

    def test_duplicate_match_hash_is_skipped_even_with_different_media_id(self):
        self.run_import()
        self.change_legacy("UPDATE media_items SET media_id=? WHERE media_id=?", ("f" * 32, self.media_ids[0]))
        result = self.run_import()
        self.assertEqual(result["media_files"]["skipped"], 5)
        self.assertEqual(len(self.rows("SELECT * FROM media_files")), 5)

    def test_destination_collision_is_not_overwritten(self):
        name = self.rows("SELECT relative_path FROM media_items ORDER BY media_id", database=self.legacy_db)[0]["relative_path"]
        destination = self.files / "matches" / self.match5 / Path(name).name
        destination.parent.mkdir(parents=True)
        destination.write_bytes(b"keep-me")
        result = self.run_import()
        self.assertEqual(result["media_files"]["failed"], 1)
        self.assertEqual(destination.read_bytes(), b"keep-me")
        self.assertNotIn(self.media_ids[0], {r["id"] for r in self.rows("SELECT id FROM media_files")})

    def test_copy_failure_rolls_back_index_and_removes_partial_file(self):
        actual_copy = importer.shutil.copyfileobj
        calls = 0

        def interrupt_once(source, output):
            nonlocal calls
            calls += 1
            if calls == 1:
                output.write(b"partial")
                raise OSError("simulated disk failure")
            return actual_copy(source, output)

        with patch.object(importer.shutil, "copyfileobj", side_effect=interrupt_once):
            result = self.run_import()
        self.assertEqual((result["media_files"]["imported"], result["media_files"]["failed"]), (4, 1))
        self.assertEqual(len(list(self.files.rglob("*.*"))), 4)
        retry = self.run_import()
        self.assertEqual((retry["media_files"]["imported"], retry["media_files"]["skipped"]), (1, 4))

    def test_wrong_copied_bytes_are_removed_and_not_indexed(self):
        def corrupt_copy(source, output):
            output.write(b"wrong bytes")

        with patch.object(importer.shutil, "copyfileobj", side_effect=corrupt_copy):
            result = self.run_import()
        self.assertEqual(result["media_files"]["failed"], 5)
        self.assertEqual(self.rows("SELECT * FROM media_files"), [])
        self.assertFalse(any(path.is_file() for path in self.files.rglob("*")))

    def test_existing_identical_unindexed_file_is_reused(self):
        source = self.rows("SELECT * FROM media_items ORDER BY media_id", database=self.legacy_db)[0]
        destination = self.files / "matches" / self.match5 / Path(source["relative_path"]).name
        destination.parent.mkdir(parents=True)
        destination.write_bytes((self.legacy / source["relative_path"]).read_bytes())
        before = destination.stat().st_mtime_ns
        self.assertFalse(self.run_import()["errors"])
        self.assertEqual(destination.stat().st_mtime_ns, before)

    def test_unsafe_paths_and_unknown_images_are_rejected_per_file(self):
        external = self.root / "outside.mp4"
        external.write_bytes(b"external")
        self.change_legacy("UPDATE media_items SET relative_path='../outside.mp4' WHERE media_id=?", (self.media_ids[0],))
        self.change_legacy("UPDATE media_items SET original_name='photo.png',display_name='photo',relative_path=? WHERE media_id=?",
                           (f"media/{self.match5}/photo.png", self.media_ids[1]))
        (self.legacy / f"media/{self.match5}/photo.png").write_bytes(b"fixture-media-1")
        result = self.run_import()
        self.assertEqual((result["media_files"]["imported"], result["media_files"]["failed"]), (3, 2))
        self.assertEqual(external.read_bytes(), b"external")

    def test_writes_under_legacy_or_historical_roots_are_rejected(self):
        before = snapshot(self.legacy)
        for dry_run in (False, True):
            with self.assertRaises(ValueError):
                importer.import_library(self.legacy, self.legacy_db, self.files, dry_run=dry_run)
            with self.assertRaises(ValueError):
                importer.import_library(self.legacy, self.target_db, self.legacy / "output", dry_run=dry_run)
        for historical in importer.HISTORY_DIRS:
            with self.assertRaises(ValueError):
                importer.validate_paths(self.legacy, historical / "app.sqlite3", self.files)
        result = self.cli("--dry-run", "--json-report", self.legacy / "report.json")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(snapshot(self.legacy), before)

    def test_missing_or_incompatible_target_is_not_created_or_modified(self):
        self.target_db.unlink()
        result = self.cli()
        self.assertEqual(result.returncode, 2)
        self.assertFalse(self.target_db.exists())
        self.assertFalse(self.files.exists())
        self.target_db.write_bytes(b"not sqlite")
        before = snapshot(self.root)
        self.assertEqual(self.cli().returncode, 2)
        self.assertEqual(snapshot(self.root), before)

    def test_non_v3_legacy_is_rejected(self):
        self.change_legacy("PRAGMA user_version = 2")
        before = snapshot(self.root)
        self.assertEqual(self.cli().returncode, 2)
        self.assertEqual(snapshot(self.root), before)

    def test_json_report_is_replaced_atomically_without_changing_source(self):
        report_path = self.root / "report.json"
        report_path.write_text("old report", encoding="utf-8")
        before = snapshot(self.legacy)
        for _ in range(2):
            previous_inode = report_path.stat().st_ino
            result = self.cli("--dry-run", "--json-report", report_path)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(report_path.read_text(encoding="utf-8"))["matches"]["pending"], 2)
            self.assertNotEqual(report_path.stat().st_ino, previous_inode)
        self.assertEqual(snapshot(self.legacy), before)

    def test_invalid_match_rolls_back_referees_and_skips_its_media(self):
        actual_insert = importer.insert

        def reject_u2(db, table, values):
            if table == "match_referees" and values["role"] == "U2":
                raise sqlite3.IntegrityError("simulated target constraint failure")
            return actual_insert(db, table, values)

        with patch.object(importer, "insert", side_effect=reject_u2):
            result = self.run_import()
        self.assertEqual((result["matches"]["imported"], result["matches"]["failed"]), (1, 1))
        self.assertEqual((result["media_files"]["imported"], result["media_files"]["failed"]), (2, 3))
        self.assertEqual({r["name"] for r in self.rows("SELECT name FROM referees")}, {"张三", "李四"})
        self.assertEqual(self.rows("PRAGMA foreign_key_check"), [])

    def test_uncheckpointed_wal_is_rejected_without_touching_source(self):
        with closing(sqlite3.connect(self.legacy_db)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("UPDATE matches SET event='WAL 赛事'")
            db.commit()
            before = snapshot(self.root)
            with self.assertRaisesRegex(ValueError, "wal"):
                self.run_import(dry_run=True)
            self.assertEqual(snapshot(self.root), before)


if __name__ == "__main__":
    unittest.main()
