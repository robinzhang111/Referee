from hashlib import sha256
import json
import os
import re
from pathlib import Path

from fastapi import HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.base import new_id
from app.db.models import Clip, ClipKeyframe, MediaFile
from app.media import (
    MediaError, extract_waveform, infer_media_type,
    probe_media, safe_resolve, write_stream_atomic,
)
from app.schemas.media import MediaFileOut, MediaLinkIn, MediaUpdateIn
from app.media.storage import directory_names, next_archive_filename, replace_files, resolve_stored_path
from app.services.maintenance_service import guard_clip_artifacts
from app.services.match_service import ensure_storage_folder, get_match


RANGE_BUFFER_BYTES = 512 * 1024
FINGERPRINT_SAMPLE_BYTES = 2 * 1024 * 1024
LINKED_FILE_MISSING = "关联的本机原片已移动或不存在，请检查路径"


def iter_file_range(path: Path, start: int, end: int):
    with path.open("rb", buffering=RANGE_BUFFER_BYTES) as stream:
        stream.seek(start)
        remaining = end - start + 1
        while remaining > 0 and (chunk := stream.read(min(RANGE_BUFFER_BYTES, remaining))):
            yield chunk
            remaining -= len(chunk)


def file_path(settings: Settings, relative_path: str) -> Path:
    try:
        path = resolve_stored_path(settings, relative_path)
        if path == settings.files_dir.resolve():
            raise ValueError("Expected a file path")
        return path
    except ValueError as error:
        raise HTTPException(400, "素材路径不安全") from error


def resolve_media_path(settings: Settings, media: MediaFile, *, require_file: bool = True) -> Path:
    if media.source_mode == "linked":
        path = Path(media.external_path or "")
        if not path.is_absolute() or (require_file and not path.is_file()):
            raise HTTPException(404, LINKED_FILE_MISSING)
        return path
    path = file_path(settings, media.relative_path)
    if require_file and not path.is_file():
        raise HTTPException(404, "素材文件不存在")
    return path


def get_media(db: Session, media_id: str) -> MediaFile:
    media = db.get(MediaFile, media_id)
    if media is None:
        raise HTTPException(404, "素材不存在")
    return media


def output(settings: Settings, media: MediaFile) -> MediaFileOut:
    fields = {column.name: getattr(media, column.name) for column in MediaFile.__table__.columns}
    fields.pop("relative_path")
    waveform_path = fields.pop("waveform_path")
    has_waveform = bool(waveform_path and (media.source_mode == "linked"
                                         or file_path(settings, waveform_path).is_file()))
    base_url = f"/api/media/{media.id}"
    return MediaFileOut(
        **fields, has_waveform=has_waveform, stream_url=f"{base_url}/stream",
        download_url=f"{base_url}/download",
        waveform_url=f"{base_url}/waveform" if has_waveform else None,
    )


def list_media(db: Session, settings: Settings, match_id: str):
    get_match(db, match_id)
    items = db.scalars(select(MediaFile).where(MediaFile.match_id == match_id)
                       .order_by(MediaFile.imported_at.asc(), MediaFile.id.asc())).all()
    return {"items": [output(settings, item) for item in items]}


def artifact_paths(db: Session, settings: Settings, media: MediaFile) -> list[Path]:
    relatives = [media.waveform_path]
    if media.source_mode == "managed":
        relatives.append(media.relative_path)
    for clip in db.scalars(select(Clip).where(Clip.media_id == media.id)):
        relatives.extend((clip.relative_path, clip.thumbnail_path))
        relatives.extend(db.scalars(select(ClipKeyframe.relative_path).where(ClipKeyframe.clip_id == clip.id)))
    return [file_path(settings, relative) for relative in relatives if relative]


@guard_clip_artifacts
def upload_media(
    db: Session, settings: Settings, match_id: str, upload: UploadFile,
    media_type: str | None, camera_label: str, period_label: str, notes: str,
) -> tuple[bool, MediaFileOut]:
    match = get_match(db, match_id)
    original_name = upload.filename or "upload"
    kind = media_type if media_type is not None else infer_media_type(original_name)
    if kind not in {"video", "audio", "scoresheet", "doc"}:
        raise HTTPException(422, "不支持的 media_type")
    ext = Path(original_name).suffix.lower()
    if not re.fullmatch(r"\.[a-z0-9]+", ext):
        ext = ".bin"
    media_id = new_id()
    folder = ensure_storage_folder(db, settings, match)
    directory = file_path(settings, f"{folder}/原始素材")
    temporary = directory / f".{media_id}.upload{ext}"
    created_paths = [temporary]
    old_paths = []
    try:
        size, digest = write_stream_atomic(iter(lambda: upload.file.read(1024 * 1024), b""), temporary)
        duplicate = db.scalar(select(MediaFile).where(
            MediaFile.match_id == match.id, MediaFile.sha256 == digest,
        ))
        if duplicate is not None and not (kind == "scoresheet" and duplicate.media_type == "scoresheet"):
            return True, output(settings, duplicate)

        names = directory_names(directory)
        names.extend(Path(relative).name for relative in db.scalars(select(MediaFile.relative_path).where(
            MediaFile.match_id == match.id, MediaFile.media_type == kind,
        )))
        filename = next_archive_filename(match, kind, ext, names)
        destination = safe_resolve(settings.files_dir, f"{folder}/原始素材/{filename}")

        # Documents need no FFmpeg metadata and may be arbitrary PDF/Office files.
        metadata = probe_media(temporary) if kind != "doc" else None
        waveform_path = None
        if metadata is not None and metadata.has_audio and kind in {"video", "audio"}:
            waveform_path = f"{folder}/.cache/{media_id}.waveform.json"
            waveform = file_path(settings, waveform_path)
            created_paths.append(waveform)
            extract_waveform(temporary, waveform)
        media = MediaFile(
            id=media_id, match_id=match.id, media_type=kind, original_name=original_name,
            display_name=filename, relative_path=f"{folder}/原始素材/{filename}",
            file_size=size, sha256=digest,
            duration_sec=metadata.duration_sec if metadata else None,
            fps=metadata.fps if metadata else None, width=metadata.width if metadata else None,
            height=metadata.height if metadata else None,
            has_audio=metadata.has_audio if metadata else False, waveform_path=waveform_path,
            camera_label=camera_label, period_label=period_label, notes=notes,
        )
        if kind == "scoresheet":
            for old in db.scalars(select(MediaFile).where(
                MediaFile.match_id == match.id, MediaFile.media_type == "scoresheet",
            )).all():
                old_paths.extend(artifact_paths(db, settings, old))
                db.delete(old)
            db.flush()
        db.add(media)
        db.flush()
        result = output(settings, media)
        if destination.exists() and destination not in old_paths:
            raise HTTPException(409, "同名素材文件已存在")
        with replace_files(((temporary, destination),)):
            db.commit()
    except Exception as error:
        db.rollback()
        for path in created_paths:
            path.unlink(missing_ok=True)
        if isinstance(error, MediaError):
            raise HTTPException(422, "媒体探测或波形生成失败") from error
        if isinstance(error, OSError):
            raise HTTPException(500, "无法写入素材文件") from error
        raise
    finally:
        temporary.unlink(missing_ok=True)
    for path in old_paths:
        if path != destination:
            path.unlink(missing_ok=True)
    return False, result


def _linked_source(settings: Settings, value: str) -> tuple[Path, str]:
    path = Path(value.strip().strip('"').strip())
    kind = infer_media_type(path.name)
    if (not path.is_absolute() or path.drive.startswith(("\\\\", "//"))
            or any(":" in part for part in path.parts[1:]) or kind not in {"video", "audio"}):
        raise HTTPException(422, "请提供本机视频或音频文件的绝对路径")
    try:
        path = path.resolve(strict=True)
        if not path.is_file():
            raise ValueError("Expected a regular file")
    except (OSError, RuntimeError, ValueError) as error:
        raise HTTPException(422, "本机原片不存在或不是普通文件") from error
    # Match deletion recursively removes its system-owned storage directory.
    if any(path.is_relative_to(root.resolve()) for root in (settings.files_dir, settings.data_dir)):
        raise HTTPException(422, "请选用系统存储目录以外的本机原片")
    return path, kind


def _fast_fingerprint(path: Path) -> tuple[int, str]:
    with path.open("rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        digest = sha256(size.to_bytes(8, "big"))
        digest.update(stream.read(FINGERPRINT_SAMPLE_BYTES))
        stream.seek(max(0, size - FINGERPRINT_SAMPLE_BYTES))
        digest.update(stream.read(FINGERPRINT_SAMPLE_BYTES))
    return size, f"fast:{digest.hexdigest()}"


@guard_clip_artifacts
def link_media(db: Session, settings: Settings, match_id: str, payload: MediaLinkIn) -> tuple[bool, MediaFileOut]:
    match = get_match(db, match_id)
    source, inferred_kind = _linked_source(settings, payload.source_path)
    kind = payload.media_type or inferred_kind
    try:
        size, digest = _fast_fingerprint(source)
        metadata = probe_media(source)
    except (MediaError, OSError) as error:
        raise HTTPException(422, "本机原片无法读取或不是有效的音视频") from error
    if (not metadata.duration_sec or metadata.duration_sec <= 0
            or (kind == "video" and not metadata.has_video)
            or (kind == "audio" and not metadata.has_audio)):
        raise HTTPException(422, "本机原片缺少所选素材类型的有效音视频流")
    duplicate = db.scalar(select(MediaFile).where(
        MediaFile.match_id == match_id, MediaFile.sha256 == digest,
    ))
    if duplicate is not None:
        return True, output(settings, duplicate)
    media_id = new_id()
    waveform_path = None
    if metadata.has_audio:
        folder = ensure_storage_folder(db, settings, match)
        waveform_path = f"{folder}/.cache/{media_id}.waveform.json"
    media = MediaFile(
        id=media_id, match_id=match_id, media_type=kind, original_name=source.name, display_name=source.name,
        source_mode="linked", external_path=str(source), relative_path=f"linked/{media_id}/{source.name}",
        file_size=size, sha256=digest, duration_sec=metadata.duration_sec, fps=metadata.fps,
        width=metadata.width, height=metadata.height, has_audio=metadata.has_audio, waveform_path=waveform_path,
        camera_label=payload.camera_label, period_label=payload.period_label, notes=payload.notes,
    )
    db.add(media)
    db.flush()
    result = output(settings, media)
    db.commit()
    return False, result


def update_media(db: Session, settings: Settings, media_id: str, payload: MediaUpdateIn):
    media = get_media(db, media_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(media, field, value)
    db.flush()
    return output(settings, media)


@guard_clip_artifacts
def delete_media(db: Session, settings: Settings, media_id: str):
    media = get_media(db, media_id)
    paths = artifact_paths(db, settings, media)
    db.delete(media)
    db.commit()
    for path in paths:
        path.unlink(missing_ok=True)


@guard_clip_artifacts
def read_waveform(db: Session, settings: Settings, media_id: str):
    media = get_media(db, media_id)
    source = resolve_media_path(settings, media) if media.source_mode == "linked" else None
    if not media.waveform_path:
        raise HTTPException(404, "波形不存在")
    path = file_path(settings, media.waveform_path)
    if not path.is_file():
        if source is None:
            raise HTTPException(404, "波形不存在")
        try:
            extract_waveform(source, path)
        except (MediaError, OSError) as error:
            if not source.is_file():
                raise HTTPException(404, LINKED_FILE_MISSING) from error
            raise HTTPException(422, "本机原片波形生成失败") from error
    return {**json.loads(path.read_text(encoding="utf-8")), "media_id": media.id}
