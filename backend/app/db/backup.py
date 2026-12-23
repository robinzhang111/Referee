from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import tempfile

from app.db.base import utc_now
from app.media import safe_resolve
from app.media.storage import resolve_stored_path


def _check_database(connection: sqlite3.Connection):
    if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("数据库完整性校验失败")
    if connection.execute("PRAGMA foreign_key_check").fetchall():
        raise ValueError("数据库外键校验失败")


def _copy_database(source: Path, target: Path):
    if not source.is_file():
        raise ValueError("源数据库文件不存在")
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as source_db:
        _check_database(source_db)
        target.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive creation prevents a racing request from overwriting an existing database.
        with target.open("xb"):
            pass
        try:
            with closing(sqlite3.connect(target)) as target_db:
                source_db.backup(target_db)
                _check_database(target_db)
                target_db.execute("PRAGMA journal_mode = DELETE")
        except Exception:
            target.unlink(missing_ok=True)
            raise


def backup_database(source_db_path: str | Path, target_dir: str | Path) -> dict:
    source = Path(source_db_path).resolve()
    directory = Path(target_dir).resolve()
    if directory.exists() and (not directory.is_dir() or any(directory.iterdir())):
        raise ValueError("备份目标必须为空目录或不存在的路径")
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / "app.sqlite3"
    _copy_database(source, target)
    with target.open("rb") as backup_file:
        digest = hashlib.file_digest(backup_file, "sha256").hexdigest()
    return {"backup_db_path": str(target), "integrity": "ok", "foreign_keys": "ok", "sha256": digest}


def restore_database(backup_db_path: str | Path, target_db_path: str | Path) -> Path:
    source = Path(backup_db_path).resolve()
    target = Path(target_db_path).resolve()
    if any(Path(str(target) + suffix).exists() for suffix in ("", "-wal", "-shm")):
        raise ValueError("恢复目标或其 WAL/SHM 文件已存在，拒绝覆盖")
    _copy_database(source, target)
    return target


def backup_full(settings, target_dir, include_files):
    destination = Path(target_dir).resolve()
    files_dir = settings.files_dir.resolve()
    legacy = settings.data_dir / "files"
    if any(destination.is_relative_to(root) or root.is_relative_to(destination)
           for root in (files_dir, legacy)):
        raise ValueError("备份目录不得与在线素材目录重叠")
    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        raise ValueError("备份目标必须为空目录或不存在的路径")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".b-", dir=destination.parent) as temporary:
        staged = Path(temporary)
        result = backup_database(settings.db_path, staged)
        db_file = Path(result["backup_db_path"])
        count = file_bytes = 0
        if include_files:
            if not files_dir.is_dir():
                raise ValueError("在线素材目录不存在")
            target_files = staged / "files"
            target_files.mkdir()
            for folder, dirs, names in os.walk(files_dir, onerror=_raise_walk_error):
                parent = Path(folder)
                if any((parent / name).is_symlink() or _is_junction(parent / name)
                       for name in (*dirs, *names)):
                    raise ValueError("素材目录包含链接，无法完整备份")
                target = target_files / parent.relative_to(files_dir)
                target.mkdir(parents=True, exist_ok=True)
                for name in names:
                    copied = Path(shutil.copyfile(parent / name, target / name))
                    count += 1
                    file_bytes += copied.stat().st_size
            with closing(sqlite3.connect(db_file.as_uri() + "?mode=ro", uri=True)) as snapshot:
                for (relative,) in snapshot.execute(
                    "SELECT relative_path FROM media_files UNION SELECT waveform_path FROM media_files "
                    "UNION SELECT relative_path FROM clips UNION SELECT thumbnail_path FROM clips "
                    "UNION SELECT relative_path FROM clip_keyframes"
                ):
                    if not relative:
                        continue
                    target = safe_resolve(target_files, relative)
                    if target.is_file():
                        continue
                    source = resolve_stored_path(settings, relative)
                    if not source.is_file():
                        raise ValueError(f"已索引文件缺失：{relative}")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, target)
                    count += 1
                    file_bytes += target.stat().st_size
        summary = {"target_dir": str(destination), "db_sha256": result["sha256"],
                   "files_copied": count, "total_bytes": db_file.stat().st_size + file_bytes,
                   "integrity": result["integrity"]}
        manifest = {**summary, "created_at": utc_now().isoformat(), "include_files": include_files,
                    "foreign_keys": result["foreign_keys"], "files_bytes": file_bytes}
        (staged / "backup_manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8",
        )
        existed = destination.is_dir()
        if existed:
            destination.rmdir()  # Fails if anything appeared after initial validation.
        try:
            staged.rename(destination)
        except OSError:
            if existed:
                destination.mkdir(exist_ok=True)
            raise
    return summary


def _raise_walk_error(error):
    raise error


def _is_junction(path):
    # Windows also reports mount-point reparse tags on Python 3.11.
    try:
        return getattr(path.lstat(), "st_reparse_tag", 0) == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)
    except FileNotFoundError:
        return False
