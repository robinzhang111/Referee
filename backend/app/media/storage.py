"""Archive names, safe paths, atomic writes and inclusive HTTP byte ranges."""

import hashlib
import os
import re
import tempfile
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path, PureWindowsPath
import shutil


class RangeNotSatisfiableError(ValueError):
    """The requested single byte range cannot be served."""


def infer_media_type(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext in {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mpeg", ".mpg",
               ".ts", ".mts", ".m2ts", ".wmv"}:
        return "video"
    if ext in {".wav", ".mp3", ".aac", ".m4a", ".flac", ".ogg", ".opus", ".wma"}:
        return "audio"
    if ext in {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif", ".webp"}:
        return "scoresheet"
    return "doc"


def sanitize_filename_part(text: str, max_len: int = 32) -> str:
    if not isinstance(max_len, int) or max_len < 1:
        raise ValueError("max_len must be a positive integer")
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f-\x9f]', "-", text).strip(" .")[:max_len].rstrip(" .")
    if re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", cleaned, re.I):
        cleaned = ("_" + cleaned)[:max_len]
    return cleaned or "_"


def build_match_prefix(match_date: str, event_name: str, home_team: str, away_team: str) -> str:
    date, home, away = map(sanitize_filename_part, (match_date, home_team, away_team))
    event = f"_{sanitize_filename_part(event_name)}" if event_name.strip() else ""
    return f"{date}{event}_{home}VS{away}"


def next_sequence(names, prefix, *, file_extensions=False):
    suffix = r"(?:\.[^.]+)" if file_extensions else ""
    pattern = re.compile(re.escape(prefix) + r"([0-9]+)" + suffix, re.IGNORECASE)
    return 1 + max((int(match[1]) for name in names if (match := pattern.fullmatch(name))), default=0)


def directory_names(directory):
    return [path.name for path in directory.iterdir()] if directory.is_dir() else []


def build_archive_filename(
    match_date: str, event_name: str, home_team: str, away_team: str,
    kind: str, ext: str, index: int = 1,
) -> str:
    labels = {"video": "视频", "audio": "音频", "scoresheet": "记录表", "doc": "文档"}
    if kind not in labels:
        raise ValueError(f"Unknown media kind: {kind}")
    if not isinstance(index, int) or index < 1:
        raise ValueError("index must be a positive integer")
    extension = ext.lstrip(".").lower()
    if not re.fullmatch(r"[a-z0-9]+", extension):
        raise ValueError("ext must be a simple file extension")
    prefix = build_match_prefix(match_date, event_name, home_team, away_team)
    label = labels[kind] + (str(index) if kind != "scoresheet" else "")
    return f"{prefix}_{label}.{extension}"


def next_archive_filename(match, kind, ext, names):
    labels = {"video": "视频", "audio": "音频", "doc": "文档"}
    index = 1
    if kind in labels:
        marker = "_" + labels[kind]
        index = next_sequence((name.rsplit(marker, 1)[-1] for name in names if marker in name),
                              "", file_extensions=True)
    return build_archive_filename(match.match_date, match.event_name, match.home_team, match.away_team,
                                  kind, ext, index)


def safe_resolve(root: Path, relative_path: str) -> Path:
    windows_path = PureWindowsPath(relative_path)
    relative = Path(relative_path.replace("\\", "/"))
    if windows_path.drive or windows_path.root or relative.is_absolute() or ":" in relative_path:
        raise ValueError("Expected a relative path without a drive or stream name")
    root = Path(root).resolve()
    target = (root / relative).resolve()
    if not target.is_relative_to(root):
        raise ValueError("Path escapes the storage root")
    return target


def resolve_stored_path(settings, relative_path: str) -> Path:
    path = safe_resolve(settings.files_dir, relative_path)
    if not path.exists() and Path(relative_path).parts[:1] in (("matches",), ("clips",), ("exports",)):
        legacy = safe_resolve(settings.data_dir / "files", relative_path)
        if legacy.is_file():
            return legacy
    return path


@contextmanager
def replace_files(pairs):
    """Restore published destinations when a later replacement or DB commit fails."""
    published = []
    try:
        for source, destination in pairs:
            backup = source.with_name(source.name + ".bak")
            if destination.exists():
                try:
                    os.link(destination, backup)
                except OSError:
                    shutil.copy2(destination, backup)
            try:
                os.replace(source, destination)
            except OSError:
                backup.unlink(missing_ok=True)
                raise
            published.append((destination, backup))
        yield
    except Exception:
        for destination, backup in reversed(published):
            if backup.exists():
                os.replace(backup, destination)
            else:
                destination.unlink(missing_ok=True)
        raise
    else:
        for _, backup in published:
            backup.unlink(missing_ok=True)


def _ensure_distinct_paths(src_path: Path, dst_path: Path) -> None:
    src, dst = Path(src_path).resolve(), Path(dst_path).resolve()
    if src == dst or (src.exists() and dst.exists() and os.path.samefile(src, dst)):
        raise ValueError("Output must not overwrite the source media")


@contextmanager
def _atomic_destination(dst_path: Path) -> Iterator[Path]:
    dst_path = Path(dst_path)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".tmp-", suffix=dst_path.suffix,
                                dir=dst_path.parent)
    os.close(fd)
    temporary = Path(name)
    try:
        yield temporary
        os.replace(temporary, dst_path)
    finally:
        temporary.unlink(missing_ok=True)


def write_stream_atomic(chunks: Iterable[bytes], dst_path: Path) -> tuple[int, str]:
    digest, size = hashlib.sha256(), 0
    with _atomic_destination(dst_path) as temporary:
        with temporary.open("wb") as stream:
            for chunk in chunks:
                stream.write(chunk)
                digest.update(chunk)
                size += len(chunk)
            stream.flush()
            os.fsync(stream.fileno())
    return size, digest.hexdigest()


def parse_byte_range(range_header: str | None, total_size: int) -> tuple[int, int] | None:
    """Return inclusive bounds, or None when no Range header was provided."""
    if not isinstance(total_size, int) or total_size < 0:
        raise ValueError("total_size must be a nonnegative integer")
    if range_header is None:
        return None
    match = re.fullmatch(r"bytes=([0-9]*)-([0-9]*)", range_header.strip(), re.I)
    if match is None or total_size == 0 or not any(match.groups()):
        raise RangeNotSatisfiableError("Invalid or unsatisfiable single byte range")
    first, last = match.groups()
    try:
        if not first:
            suffix = int(last)
            if suffix < 1:
                raise RangeNotSatisfiableError("Suffix length must be positive")
            return max(0, total_size - suffix), total_size - 1
        start = int(first)
        end = int(last) if last else total_size - 1
    except ValueError as exc:
        raise RangeNotSatisfiableError("Invalid byte range bounds") from exc
    if start >= total_size or start > end:
        raise RangeNotSatisfiableError("Byte range is outside the file")
    return start, min(end, total_size - 1)
