"""Offline, read-only V3 legacy import into an already migrated V2 database.

Only the Python 3.11+ standard library is required. Naive legacy timestamps are
interpreted as UTC. Dry runs never create the target database or media directory.
"""

import argparse
from contextlib import ExitStack, closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3
from tempfile import NamedTemporaryFile
from uuid import uuid4


PROJECT_ROOT = Path(__file__).resolve().parents[1]
HISTORY_DIRS = (PROJECT_ROOT.parent / "比赛资料库", PROJECT_ROOT.parent / "哨声检测")
MATCH_FIELDS = (
    "id", "match_format", "match_date", "match_time", "event_name", "group_name",
    "game_number", "home_team", "away_team", "score", "winner", "foul_counts",
    "tdu_notes", "special_incidents", "notes", "created_at", "updated_at",
)
MEDIA_FIELDS = (
    "id", "match_id", "media_type", "original_name", "display_name", "relative_path",
    "file_size", "sha256", "camera_label", "period_label", "notes", "imported_at",
)


def fingerprint(path):
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
            size += len(block)
    return size, digest.hexdigest()


def readonly_database(path):
    # immutable prevents SQLite from creating WAL/SHM files beside a read-only DB.
    # It ignores WAL, so reject uncheckpointed data instead of importing stale rows.
    for suffix in ("-wal", "-journal"):
        sidecar = Path(str(path) + suffix)
        if sidecar.exists() and sidecar.stat().st_size:
            raise ValueError(f"数据库有未清理的 {suffix}；请关闭对应程序后重试：{path}")
    db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
    db.row_factory = sqlite3.Row
    return db


def valid_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{32}", value):
        raise ValueError(f"ID 必须是 32 位小写 hex：{value!r}")
    return value


def utc_timestamp(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc).isoformat()


def append_notes(notes, *fields):
    for label, value in fields:
        if value and value not in notes:
            notes = (notes + "\n" if notes else "") + f"{label}：{value}"
    return notes


def match_values(row):
    if row["match_format"] not in ("5v5", "3v3"):
        raise ValueError(f"未知赛制：{row['match_format']}")
    values = {name: row[name] for name in MATCH_FIELDS if name in row.keys()}
    values.update(
        id=valid_id(row["match_id"]), event_name=row["event"],
        home_team=row["home"], away_team=row["away"], tdu_notes=row["tdu"],
        notes=append_notes(row["notes"], ("场馆", row["venue"]),
                           ("轮次", row["round_name"]), ("旧执裁信息", row["officials"])),
        created_at=utc_timestamp(row["created_at"]),
        updated_at=utc_timestamp(row["updated_at"]),
    )
    return values


def media_type(row):
    kind = row["media_type"]
    if kind in ("video", "audio", "doc", "scoresheet"):
        return kind
    if kind == "record_sheet":
        return "scoresheet"
    if kind == "document":
        return "doc"
    names = " ".join(row[key] for key in ("original_name", "display_name", "relative_path")).casefold()
    if kind == "image" and any(word in names for word in ("记录表", "scoresheet", "score_sheet", "score sheet")):
        return "scoresheet"
    raise ValueError(f"无法安全映射素材类型：{kind}（非记录表图片不自动归类）")


def insert(db, table, values):
    columns = ", ".join(values)
    placeholders = ", ".join("?" for _ in values)
    db.execute(f"INSERT INTO {table} ({columns}) VALUES ({placeholders})", tuple(values.values()))


def validate_paths(legacy_dir, target_db, target_files_dir, report_path=None):
    protected = (legacy_dir, *(path.resolve() for path in HISTORY_DIRS))
    for output in (target_db, target_files_dir, report_path):
        if output is None:
            continue
        for root in protected:
            if output == root or output.is_relative_to(root):
                raise ValueError(f"输出路径不得位于旧目录：{output}")
            if output == target_files_dir and root.is_relative_to(output):
                raise ValueError("素材目标目录不得包含旧目录")
        if output.exists() and (legacy_dir / "library.sqlite3").exists():
            if output.samefile(legacy_dir / "library.sqlite3"):
                raise ValueError("输出路径与旧库指向同一文件")
    if target_db == target_files_dir or target_db.is_relative_to(target_files_dir):
        raise ValueError("目标数据库必须位于素材目标目录之外")
    if report_path is not None:
        if (report_path == target_db or report_path.is_relative_to(target_files_dir)
                or (report_path.exists() and target_db.exists() and report_path.samefile(target_db))):
            raise ValueError("JSON 报告不得覆盖目标数据库或位于素材目标目录内")


def import_library(legacy_dir, target_db, target_files_dir, *, dry_run=False):
    legacy_dir = Path(legacy_dir).resolve()
    target_db = Path(target_db).resolve()
    target_files_dir = Path(target_files_dir).resolve()
    validate_paths(legacy_dir, target_db, target_files_dir)
    report = {"dry_run": dry_run, **{
        entity: dict(pending=0, imported=0, skipped=0, failed=0)
        for entity in ("matches", "referees", "media_files")
    }, "warnings": [], "errors": []}
    count_key = "pending" if dry_run else "imported"

    def issue(entity, identifier, error):
        report[entity]["failed"] += 1
        report["errors"].append({"entity": entity, "id": identifier, "message": str(error)})

    with ExitStack() as stack:
        source = stack.enter_context(closing(readonly_database(legacy_dir / "library.sqlite3")))
        if (source.execute("PRAGMA application_id").fetchone()[0] != 0x4D4C4942
                or source.execute("PRAGMA user_version").fetchone()[0] != 3):
            raise ValueError("来源必须是比赛资料库 V3（application_id/user_version 不匹配）")
        matches = list(source.execute("SELECT * FROM matches ORDER BY match_id"))
        media = list(source.execute("SELECT * FROM media_items ORDER BY media_id"))

        target = None
        match_ids, referee_ids, media_ids, media_hashes, indexed_paths = set(), {}, set(), set(), set()
        if target_db.exists():
            probe = stack.enter_context(closing(readonly_database(target_db)))
            # Require the WO-001 schema; this tool never creates or migrates tables.
            probe.execute(f"SELECT {', '.join(MATCH_FIELDS)} FROM matches LIMIT 0")
            probe.execute(f"SELECT {', '.join(MEDIA_FIELDS)} FROM media_files LIMIT 0")
            probe.execute("SELECT match_id, referee_id, role FROM match_referees LIMIT 0")
            match_ids = {row[0] for row in probe.execute("SELECT id FROM matches")}
            referee_ids = dict(probe.execute("SELECT name, id FROM referees"))
            media_ids = {row[0] for row in probe.execute("SELECT id FROM media_files")}
            media_hashes = set(map(tuple, probe.execute("SELECT match_id, sha256 FROM media_files")))
            indexed_paths = {row[0] for row in probe.execute("SELECT relative_path FROM media_files")}
            if not dry_run:
                target = stack.enter_context(closing(sqlite3.connect(target_db.as_uri() + "?mode=rw", uri=True)))
                target.execute("PRAGMA foreign_keys = ON")
        elif not dry_run:
            raise ValueError("目标数据库不存在；请先由 WO-001 完成 Alembic 迁移")

        seen_referees = set()
        for row in matches:
            match_id = row["match_id"]
            try:
                values = match_values(row)
                officials = {role: row[role.lower()].strip() for role in ("CC", "U1", "U2")}
                if values["match_format"] == "3v3" and officials.pop("U2"):
                    report["warnings"].append({"match_id": match_id, "message": "3v3 的非空 U2 已忽略"})
                if match_id in match_ids:
                    report["matches"]["skipped"] += 1
                    for name in set(officials.values()) - {""} - seen_referees:
                        if name in referee_ids:
                            report["referees"]["skipped"] += 1
                        else:
                            report["warnings"].append({"match_id": match_id, "message": f"已存在比赛不回填裁判：{name}"})
                    seen_referees.update(officials.values())
                    continue
                new_referees = {name: uuid4().hex for name in officials.values() if name and name not in referee_ids}
                if not dry_run:
                    with target:
                        insert(target, "matches", values)
                        for name, referee_id in new_referees.items():
                            insert(target, "referees", dict(id=referee_id, name=name, level="", notes="", created_at=values["created_at"]))
                        for role, name in officials.items():
                            if name:
                                insert(target, "match_referees", dict(match_id=match_id, referee_id=(new_referees | referee_ids)[name], role=role))
                report["matches"][count_key] += 1
                report["referees"][count_key] += len(new_referees)
                report["referees"]["skipped"] += len((set(officials.values()) - {""} - seen_referees) & referee_ids.keys())
                seen_referees.update(officials.values())
                referee_ids.update(new_referees)
                match_ids.add(match_id)
            except (OSError, ValueError, sqlite3.Error) as error:
                issue("matches", match_id, error)

        for row in media:
            media_id = row["media_id"]
            copied = False
            destination = None
            try:
                if media_id in media_ids or (row["match_id"], row["sha256"].lower()) in media_hashes:
                    report["media_files"]["skipped"] += 1
                    continue
                valid_id(media_id)
                match_id = valid_id(row["match_id"])
                if match_id not in match_ids:
                    raise ValueError("素材所属比赛未成功迁入")
                relative = Path(row["relative_path"])
                if relative.is_absolute() or ".." in relative.parts:
                    raise ValueError("源素材路径越界")
                original = (legacy_dir / relative).resolve()
                if not original.is_relative_to(legacy_dir / "media" / match_id):
                    raise ValueError("源素材路径必须位于 media/<match_id>/ 内")
                expected = (row["file_size"], row["sha256"].lower())
                if not re.fullmatch(r"[a-f0-9]{64}", expected[1]):
                    raise ValueError("旧索引缺少有效 SHA-256")
                if fingerprint(original) != expected:
                    raise ValueError("源素材大小或 SHA-256 校验失败")
                relative_target = Path("matches") / match_id / relative.name
                destination = (target_files_dir / relative_target).resolve()
                if not destination.is_relative_to(target_files_dir):
                    raise ValueError("目标素材路径越界")
                if relative_target.as_posix() in indexed_paths:
                    raise ValueError("目标路径已被其他素材索引占用")
                if destination.exists() and fingerprint(destination) != expected:
                    raise ValueError("目标同名文件内容不同，拒绝覆盖")
                values = dict(
                    id=media_id, match_id=match_id, media_type=media_type(row),
                    original_name=row["original_name"], display_name=row["display_name"],
                    relative_path=relative_target.as_posix(), file_size=expected[0], sha256=expected[1],
                    camera_label=row["camera"], period_label=row["period"],
                    notes=append_notes(row["notes"], ("来源", row["source"])),
                    imported_at=utc_timestamp(row["imported_at"]),
                )
                if not dry_run:
                    with target:
                        insert(target, "media_files", values)
                        if not destination.exists():
                            destination.parent.mkdir(parents=True, exist_ok=True)
                            with destination.open("xb") as output:
                                copied = True
                                with original.open("rb") as stream:
                                    shutil.copyfileobj(stream, output)
                            if fingerprint(destination) != expected:
                                raise ValueError("复制结果大小或 SHA-256 校验失败")
                report["media_files"][count_key] += 1
                media_ids.add(media_id)
                media_hashes.add((match_id, expected[1]))
                indexed_paths.add(relative_target.as_posix())
            except (OSError, ValueError, sqlite3.Error) as error:
                if copied:
                    try:
                        destination.unlink(missing_ok=True)
                    except OSError as cleanup_error:
                        error = OSError(f"{error}；残留文件清理失败：{destination}：{cleanup_error}")
                issue("media_files", media_id, error)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy-dir", type=Path, required=True)
    parser.add_argument("--target-db", type=Path, required=True)
    parser.add_argument("--target-files-dir", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json-report", type=Path)
    args = parser.parse_args(argv)
    try:
        report_path = args.json_report.resolve() if args.json_report else None
        validate_paths(args.legacy_dir.resolve(), args.target_db.resolve(), args.target_files_dir.resolve(), report_path)
        report = import_library(args.legacy_dir, args.target_db, args.target_files_dir, dry_run=args.dry_run)
        output = json.dumps(report, ensure_ascii=False, indent=2)
        if report_path:
            report_path.parent.mkdir(parents=True, exist_ok=True)
            # Replace the directory entry so an existing hard link cannot alter source bytes.
            temporary_report = None
            try:
                with NamedTemporaryFile(mode="w", encoding="utf-8", dir=report_path.parent, delete=False) as stream:
                    temporary_report = Path(stream.name)
                    stream.write(output + "\n")
                temporary_report.replace(report_path)
            finally:
                if temporary_report is not None:
                    temporary_report.unlink(missing_ok=True)
        print(output)
        return 1 if report["errors"] else 0
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(2, f"迁移未执行或中断：{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
