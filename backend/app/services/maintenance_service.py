from collections import defaultdict
from contextlib import closing
from datetime import datetime
from functools import wraps
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
from threading import Lock
from typing import get_args

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.db.backup import _is_junction
from app.db.base import new_id
from app.db.models import Clip, ClipKeyframe, Match, MatchReferee, MediaFile, Referee
from app.media import safe_resolve
from app.media.storage import directory_names, next_archive_filename, resolve_stored_path
from app.schemas.system import ModelSlot


ROOT = Path(__file__).resolve().parents[3]
HISTORY = (ROOT.parent / "比赛资料库", ROOT.parent / "哨声检测")
MANAGED = ("matches", "clips")
MODEL_LOCK = Lock()
ARTIFACT_LOCK = Lock()


def guard_clip_artifacts(function):
    @wraps(function)
    def guarded(*args, **kwargs):
        with ARTIFACT_LOCK:
            return function(*args, **kwargs)
    return guarded


def writable_path(path, *, extra_roots=()):
    path = Path(path).resolve()
    if any(path.is_relative_to(root.resolve()) for root in (*HISTORY, *extra_roots)):
        raise ValueError("禁止写入旧资料目录")
    return path


def _files(root, category):
    base = root / category
    if any(path.is_symlink() or _is_junction(path)
           for path in [base, *[parent for parent in base.parents if parent.is_relative_to(root)]]):
        return
    for folder, dirs, names in os.walk(base):
        parent = Path(folder)
        dirs[:] = [name for name in dirs
                   if not (parent / name).is_symlink() and not _is_junction(parent / name)]
        for name in names:
            file = parent / name
            try:
                if not file.is_symlink() and file.is_file():
                    yield file.relative_to(root), file.stat().st_size
            except FileNotFoundError:
                continue


def _storage_category(relative):
    parts = relative.parts
    if len(parts) >= 2 and parts[0] in (*MANAGED, "exports", "导出文件"):
        category = parts[0]
        return ("exports", None) if category in ("exports", "导出文件") else (category, parts[1])
    if len(parts) >= 3:
        if parts[1] == "原始素材" or (parts[1] == ".cache" and relative.name.endswith(".waveform.json")):
            return "matches", parts[0]
        if parts[1] in ("片段", "关键帧", ".cache"):
            return "clips", parts[0]
    return None, None


def _storage_files(settings):
    root = settings.files_dir
    if root.is_dir():
        for folder in root.iterdir():
            bases = [folder.name] if folder.name in (*MANAGED, "exports", "导出文件") else [
                folder.name + "/" + name for name in ("原始素材", "片段", "关键帧", ".cache")
            ]
            for base in bases:
                yield from _files(root, base)
    legacy = settings.data_dir / "files"
    if legacy != root:
        for base in (*MANAGED, "exports"):
            for relative, size in _files(legacy, base):
                if not (root / relative).exists():
                    yield relative, size


def storage_summary(db, settings):
    categories = dict.fromkeys((*MANAGED, "exports"), 0)
    per_match = defaultdict(lambda: {"media_bytes": 0, "clip_bytes": 0})
    for relative, size in _storage_files(settings):
        category, owner = _storage_category(relative)
        categories[category] += size
        if owner is not None:
            key = "media_bytes" if category == "matches" else "clip_bytes"
            per_match[owner][key] += size
    matches = []
    for match in db.scalars(select(Match)):
        sizes = per_match[match.id].copy()
        if match.storage_folder:
            for key, size in per_match[match.storage_folder].items():
                sizes[key] += size
        matches.append({"match_id": match.id, "match_date": match.match_date,
                        "event_name": match.event_name, "home_team": match.home_team,
                        "away_team": match.away_team, "storage_folder": match.storage_folder,
                        **sizes, "total_bytes": sum(sizes.values())})
    matches.sort(key=lambda row: (-row["total_bytes"], row["match_id"]))
    return {"data_dir": str(settings.data_dir), "files_dir": str(settings.files_dir),
            "db_size_bytes": settings.db_path.stat().st_size if settings.db_path.exists() else 0,
            "total_files_bytes": sum(categories.values()), "categories": categories, "matches": matches}


def _references(db, settings):
    paths = set()
    for field in (MediaFile.relative_path, MediaFile.waveform_path, Clip.relative_path,
                  Clip.thumbnail_path, ClipKeyframe.relative_path):
        statement = select(field).where(field.is_not(None), field != "")
        if field is MediaFile.relative_path:
            statement = statement.where(MediaFile.source_mode == "managed")
        for relative in db.scalars(statement):
            try:
                paths.add(resolve_stored_path(settings, relative))
            except ValueError:
                continue
    return paths


def list_orphans(db, settings):
    indexed = _references(db, settings)
    items = [{"relative_path": relative.as_posix(), "size_bytes": size, "category": category}
             for relative, size in _storage_files(settings)
             if (category := _storage_category(relative)[0]) in MANAGED
             and resolve_stored_path(settings, relative.as_posix()) not in indexed]
    items.sort(key=lambda row: row["relative_path"])
    return {"items": items, "total_bytes": sum(item["size_bytes"] for item in items)}


@guard_clip_artifacts
def clean_orphans(db, settings, relative_paths):
    root = writable_path(settings.files_dir)
    legacy = writable_path(settings.data_dir / "files")
    targets = set()
    for name in relative_paths:
        relative = Path(name.replace("\\", "/"))
        candidate = resolve_stored_path(settings, relative.as_posix())
        if (_storage_category(relative)[0] not in MANAGED or ".." in relative.parts
                or candidate not in (root / relative, legacy / relative)
                or any(parent.is_symlink() or _is_junction(parent)
                       for parent in (candidate, *candidate.parents) if parent not in (root, legacy))):
            raise ValueError("仅可清理比赛素材目录下的普通文件")
        targets.add(writable_path(candidate))
    # Keep the reference check and unlink under a SQLite writer reservation.
    db.execute(text("BEGIN IMMEDIATE"))
    indexed = _references(db, settings)
    count = freed = 0
    for path in sorted(targets - indexed):
        try:
            if path.is_symlink() or not path.is_file():
                continue
            size = path.stat().st_size
            path.unlink()
        except FileNotFoundError:
            continue
        count += 1
        freed += size
    return {"deleted_count": count, "freed_bytes": freed}


def _model_dir():
    return Path(os.environ.get("REFEREE_MODELS_DIR") or ROOT / "models").resolve()


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _model_status(directory, slot):
    model = directory / slot
    size = model.stat().st_size if model.is_file() else 0
    return {"slot": slot, "installed": size > 0, "size_bytes": size,
            "has_meta": model.with_suffix(".meta.json").is_file(),
            "sha256": _digest(model) if size else None}


def model_status():
    directory = _model_dir()
    with MODEL_LOCK:
        return {"models_dir": str(directory),
                "items": [_model_status(directory, slot) for slot in get_args(ModelSlot)]}


def install_model(slot, model_file, meta_file):
    directory = writable_path(_model_dir())
    with tempfile.TemporaryDirectory(prefix="referee-onnx-") as temporary:
        model = Path(temporary) / slot
        with model.open("wb") as output:
            shutil.copyfileobj(model_file.file, output, length=1024 * 1024)
        if not model.stat().st_size:
            raise ValueError("ONNX 文件为空")
        digest = _digest(model)
        meta = model.with_suffix(".meta.json")
        if meta_file is not None:
            metadata = json.load(meta_file.file)
            if not isinstance(metadata, dict):
                raise ValueError("模型元数据必须是 JSON 对象")
            if "sha256" in metadata and str(metadata["sha256"]).lower() != digest:
                raise ValueError("模型 SHA-256 与元数据不一致")
            if "sha256" in metadata:
                metadata["sha256"] = digest
            meta.write_text(json.dumps(metadata, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        try:
            import onnxruntime as ort

            options = ort.SessionOptions()
            options.intra_op_num_threads = 1
            # Bytes enforce a self-contained graph, without external ONNX data files.
            ort.InferenceSession(model.read_bytes(), sess_options=options,
                                 providers=["CPUExecutionProvider"])
        except Exception as error:
            raise ValueError(f"ONNX Runtime 无法加载模型：{error}") from error

        with MODEL_LOCK:
            directory.mkdir(parents=True, exist_ok=True)
            _install_model_files(directory, model, meta)
            return _model_status(directory, slot)


def _install_model_files(directory, model, meta):
    with tempfile.TemporaryDirectory(prefix=".install-", dir=directory) as temporary:
        staged = Path(temporary)
        files = [(source, directory / source.name) for source in (model, meta)]
        for source, target in files:
            if target.is_symlink() or (target.exists() and not target.is_file()):
                raise ValueError("模型目标必须为普通文件")
            if source.exists():
                shutil.copyfile(source, staged / source.name)
            if target.exists():
                shutil.copyfile(target, staged / (source.name + ".old"))
        replaced = []
        try:
            for source, target in files:
                if source.exists():
                    os.replace(staged / source.name, target)
                else:
                    target.unlink(missing_ok=True)
                replaced.append(target)
        except OSError:
            for target in reversed(replaced):
                previous = staged / (target.name + ".old")
                if previous.exists():
                    os.replace(previous, target)
                else:
                    target.unlink(missing_ok=True)
            raise


def _legacy_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{32}", value):
        raise ValueError("旧库 ID 必须是 32 位小写十六进制")
    return value


def _legacy_rows(root):
    path = root / "library.sqlite3"
    if not path.is_file() or not path.resolve().is_relative_to(root):
        raise ValueError("找不到有效的旧库 library.sqlite3")
    path = path.resolve()
    for suffix in ("-wal", "-journal"):
        sidecar = path.with_name(path.name + suffix)
        if sidecar.is_file() and sidecar.stat().st_size:
            raise ValueError("旧库存在未检查点的日志，请关闭旧程序后重试")
    # Immutable read-only mode prevents creating sidecars in the historical directory.
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as source:
        source.row_factory = sqlite3.Row
        if (source.execute("PRAGMA application_id").fetchone()[0] != 0x4D4C4942
                or source.execute("PRAGMA user_version").fetchone()[0] != 3):
            raise ValueError("来源必须是比赛资料库 V3")
        return (source.execute("SELECT * FROM matches ORDER BY match_id").fetchall(),
                source.execute("SELECT * FROM media_items ORDER BY media_id").fetchall())


def _append_notes(notes, **fields):
    return "\n".join(filter(None, [notes, *(f"{name}：{value}" for name, value in fields.items()
                                           if value and value not in notes)]))


def _legacy_match(row):
    fields = ("match_date", "match_format", "match_time", "group_name", "game_number",
              "score", "winner", "foul_counts", "special_incidents")
    values = {name: row[name] for name in fields}
    if values["match_format"] not in ("5v5", "3v3"):
        raise ValueError("未知赛制")
    return values | {
        "id": _legacy_id(row["match_id"]), "event_name": row["event"], "home_team": row["home"],
        "away_team": row["away"], "tdu_notes": row["tdu"],
        "notes": _append_notes(row["notes"], 场馆=row["venue"], 轮次=row["round_name"], 旧执裁信息=row["officials"]),
        "created_at": datetime.fromisoformat(row["created_at"]),
        "updated_at": datetime.fromisoformat(row["updated_at"]),
    }


def _legacy_kind(row):
    kind = {"record_sheet": "scoresheet", "document": "doc"}.get(row["media_type"], row["media_type"])
    if kind == "image":
        names = " ".join(row[key] for key in ("original_name", "display_name", "relative_path")).casefold()
        if any(word in names for word in ("记录表", "scoresheet", "score_sheet", "score sheet")):
            kind = "scoresheet"
    if kind not in ("video", "audio", "scoresheet", "doc"):
        raise ValueError("无法安全映射旧素材类型")
    return kind


def _legacy_media(row, root, target, match, indexed):
    match_id = _legacy_id(row["match_id"])
    original = safe_resolve(root, row["relative_path"])
    if not original.is_relative_to(root / "media" / match_id):
        raise ValueError("源素材路径必须位于 media/<match_id>/ 内")
    digest = row["sha256"].lower()
    if not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("旧索引缺少有效 SHA-256")
    expected = (row["file_size"], digest)
    if (original.stat().st_size, _digest(original)) != expected:
        raise ValueError("旧素材大小或 SHA-256 校验失败")
    directory = safe_resolve(target, f"{match.storage_folder}/原始素材")
    names = directory_names(directory)
    names.extend(path.name for path in indexed if path.parent == directory)
    kind = _legacy_kind(row)
    ext = original.suffix if re.fullmatch(r"\.[a-z0-9]+", original.suffix, re.I | re.ASCII) else ".bin"
    filename = next_archive_filename(match, kind, ext, names)
    relative = f"{match.storage_folder}/原始素材/{filename}"
    destination = writable_path(safe_resolve(target, relative), extra_roots=(root,))
    if destination.exists() and (destination.stat().st_size, _digest(destination)) != expected:
        raise ValueError("目标同名文件内容不同，拒绝覆盖")
    return original, destination, {
        "id": _legacy_id(row["media_id"]), "match_id": match_id, "relative_path": relative,
        "file_size": expected[0], "sha256": digest, "media_type": kind,
        "original_name": row["original_name"], "display_name": filename,
        "camera_label": row["camera"], "period_label": row["period"],
        "notes": _append_notes(row["notes"], 来源=row["source"]),
        "imported_at": datetime.fromisoformat(row["imported_at"]),
    }


@guard_clip_artifacts
def import_legacy(db, settings, legacy_dir, dry_run):
    from app.services.match_service import allocate_storage_folder

    planned = {}
    root = Path(legacy_dir).resolve()
    target = writable_path(settings.files_dir, extra_roots=(root,))
    database = writable_path(settings.db_path, extra_roots=(root,))
    if root.is_relative_to(target) or (database.exists() and (root / "library.sqlite3").is_file()
                                       and database.samefile(root / "library.sqlite3")):
        raise ValueError("源库与目标路径不得重叠")
    matches, media = _legacy_rows(root)
    entities = ("matches", "referees", "media_files")
    report = {"dry_run": dry_run, "preview": {key: [] for key in entities}, "warnings": [], "errors": []}
    report.update({key: dict(pending=0, imported=0, skipped=0, failed=0) for key in entities})

    def record(entity, item):
        report[entity]["pending" if dry_run else "imported"] += 1
        if dry_run:
            report["preview"][entity].append(item)

    def fail(entity, identifier, error):
        report[entity]["failed"] += 1
        report["errors"].append({"entity": entity, "id": identifier, "message": str(error)})

    if not dry_run:
        db.execute(text("BEGIN IMMEDIATE"))
    match_records = {match.id: match for match in db.scalars(select(Match))}
    referee_ids = dict(db.execute(select(Referee.name, Referee.id)).all())
    seen_referees = set()
    media_rows = db.execute(select(MediaFile.id, MediaFile.match_id, MediaFile.sha256, MediaFile.relative_path)).all()
    media_ids = {row.id for row in media_rows}
    digests = {(row.match_id, row.sha256) for row in media_rows}
    indexed = {safe_resolve(target, row.relative_path) for row in media_rows}
    copied = []
    try:
        for row in matches:
            match_id = row["match_id"]
            try:
                values = _legacy_match(row)
                officials = {role: row[role.lower()].strip() for role in ("CC", "U1", "U2")}
                if values["match_format"] == "3v3" and officials.pop("U2"):
                    report["warnings"].append({"match_id": match_id, "message": "3v3 的非空 U2 已忽略"})
                names = set(officials.values()) - {""}
                reused = (names - seen_referees) & referee_ids.keys()
                if match_id in match_records:
                    report["matches"]["skipped"] += 1
                else:
                    added = {name: new_id() for name in sorted(names - referee_ids.keys())}
                    match = Match(**values)
                    match.storage_folder = allocate_storage_folder(db, settings, match, planned.values())
                    if not dry_run:
                        with db.begin_nested():
                            db.add(match)
                            db.add_all(Referee(id=identifier, name=name, created_at=values["created_at"])
                                       for name, identifier in added.items())
                            db.flush()
                            known = referee_ids | added
                            db.add_all(MatchReferee(match_id=match_id, referee_id=known[name], role=role)
                                       for role, name in officials.items() if name)
                    record("matches", {"match_id": match_id, **{key: values[key] for key in
                           ("match_date", "event_name", "home_team", "away_team")}})
                    for name in added:
                        record("referees", {"name": name})
                    referee_ids.update(added)
                    match_records[match_id] = match
                    planned[match_id] = match.storage_folder
                seen_referees.update(names)
                report["referees"]["skipped"] += len(reused)
            except (IndexError, TypeError, ValueError, IntegrityError) as error:
                fail("matches", match_id, error)

        for row in media:
            media_id, match_id = row["media_id"], row["match_id"]
            created = None
            try:
                digest = (match_id, row["sha256"].lower())
                if media_id in media_ids or digest in digests:
                    report["media_files"]["skipped"] += 1
                    continue
                match = match_records.get(match_id)
                if match is None:
                    raise ValueError("素材所属比赛未成功迁入")
                if not match.storage_folder:
                    planned.setdefault(match_id, allocate_storage_folder(db, settings, match, planned.values()))
                    if not dry_run:
                        match.storage_folder = planned[match_id]
                    else:
                        match = Match(id=match.id, match_date=match.match_date, event_name=match.event_name,
                                      home_team=match.home_team, away_team=match.away_team,
                                      storage_folder=planned[match_id])
                original, destination, values = _legacy_media(row, root, target, match, indexed)
                if destination in indexed:
                    raise ValueError("目标路径已被其他素材索引占用")
                if not dry_run:
                    with db.begin_nested():
                        db.add(MediaFile(**values))
                        db.flush()
                        if not destination.exists():
                            destination.parent.mkdir(parents=True, exist_ok=True)
                            with original.open("rb") as source, destination.open("xb") as output:
                                created = destination
                                shutil.copyfileobj(source, output, length=1024 * 1024)
                            if (destination.stat().st_size, _digest(destination)) != (values["file_size"], values["sha256"]):
                                raise ValueError("复制结果大小或 SHA-256 校验失败")
                    if created:
                        copied.append(created)
                record("media_files", {"media_id": media_id, **{key: values[key] for key in
                       ("match_id", "media_type", "display_name", "relative_path", "file_size", "sha256")}})
                media_ids.add(media_id)
                digests.add(digest)
                indexed.add(destination)
            except (OSError, IndexError, AttributeError, TypeError, ValueError, IntegrityError) as error:
                if created:
                    created.unlink(missing_ok=True)
                fail("media_files", media_id, error)
        if not dry_run:
            db.commit()
    except Exception:
        db.rollback()
        for path in copied:
            path.unlink(missing_ok=True)
        raise
    return report
