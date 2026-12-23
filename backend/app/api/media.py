import mimetypes
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session

from pydantic import BaseModel

from app.db.session import get_db
from app.media import RangeNotSatisfiableError, parse_byte_range
from app.schemas.analysis import AnalysisRunCreateIn
from app.schemas.media import MediaFileOut, MediaLinkIn, MediaList, MediaUpdateIn, MediaUploadResponse, WaveformOut
from app.services import analysis_service, local_picker_service, media_service
from app.services.pipeline_defaults_service import load_defaults


class LocalFilePickIn(BaseModel):
    media_type: str = "video"


router = APIRouter(tags=["media"])
Db = Annotated[Session, Depends(get_db, scope="function")]


@router.get("/matches/{match_id}/media", response_model=MediaList)
def list_media(match_id: str, request: Request, db: Db):
    return media_service.list_media(db, request.app.state.settings, match_id)


@router.post("/matches/{match_id}/media/upload", response_model=MediaUploadResponse,
             response_model_exclude_unset=True, status_code=201)
def upload_media(
    match_id: str, request: Request, response: Response, db: Db,
    file: UploadFile = File(...), media_type: str | None = Form(None),
    camera_label: str = Form(""), period_label: str = Form(""), notes: str = Form(""),
    auto_process: bool = Form(False), auto_clip: bool = Form(False),
):
    state = request.app.state
    duplicate, media = media_service.upload_media(
        db, state.settings, match_id, file, media_type, camera_label, period_label, notes,
    )
    return _import_response(db, state, response, duplicate, media, auto_process, auto_clip)


@router.post("/matches/{match_id}/media/link", response_model=MediaUploadResponse,
             response_model_exclude_unset=True, status_code=201)
def link_media(match_id: str, payload: MediaLinkIn, request: Request, response: Response, db: Db):
    state = request.app.state
    duplicate, media = media_service.link_media(db, state.settings, match_id, payload)
    return _import_response(db, state, response, duplicate, media, payload.auto_process, payload.auto_clip)


def _import_response(db, state, response, duplicate, media, auto_process, auto_clip):
    response.status_code = 200 if duplicate else 201
    result = {"duplicate": duplicate, "media": media}
    if auto_process and not duplicate and media.media_type == "video":
        defaults = load_defaults(state.settings)
        payload = AnalysisRunCreateIn(
            whistle_detector=defaults.whistle_detector, possession_detector=defaults.possession_detector,
            auto_clip=auto_clip, params={"pre_roll_sec": defaults.pre_roll_sec,
                                         "post_roll_sec": defaults.post_roll_sec},
        )
        result["auto_run_id"] = analysis_service.submit_analysis(
            db, state.settings, state.task_runner, state.session_factory, media.id, payload,
        ).id
    return result


@router.post("/media/pick-local-file")
def pick_local_file(request: Request, payload: LocalFilePickIn | None = None):
    host = request.client.host if request.client else None
    if not local_picker_service.is_loopback_host(host):
        raise HTTPException(403, "仅允许本机桌面会话调用文件选择框")
    media_type = payload.media_type if payload else "video"
    try:
        return local_picker_service.pick_local_file(media_type)
    except RuntimeError as error:
        raise HTTPException(500, str(error)) from error


@router.patch("/media/{media_id}", response_model=MediaFileOut)
def update_media(media_id: str, payload: MediaUpdateIn, request: Request, db: Db):
    return media_service.update_media(db, request.app.state.settings, media_id, payload)


@router.delete("/media/{media_id}", status_code=204)
def delete_media(media_id: str, request: Request, db: Db):
    media_service.delete_media(db, request.app.state.settings, media_id)
    return Response(status_code=204)


@router.get("/media/{media_id}/stream")
def stream_media(media_id: str, request: Request, db: Db):
    media = media_service.get_media(db, media_id)
    path = media_service.resolve_media_path(request.app.state.settings, media)
    total = path.stat().st_size
    headers = {"Accept-Ranges": "bytes"}
    try:
        bounds = parse_byte_range(request.headers.get("range"), total)
    except RangeNotSatisfiableError as error:
        raise HTTPException(416, "无效的字节范围", headers={**headers, "Content-Range": f"bytes */{total}"}) from error
    start, end = bounds if bounds is not None else (0, total - 1)
    headers["Content-Length"] = str(end - start + 1)
    if bounds is not None:
        headers["Content-Range"] = f"bytes {start}-{end}/{total}"

    return StreamingResponse(
        media_service.iter_file_range(path, start, end),
        status_code=206 if bounds is not None else 200, headers=headers,
        media_type=mimetypes.guess_type(path.name)[0] or "application/octet-stream",
    )


@router.get("/media/{media_id}/download")
def download_media(media_id: str, request: Request, db: Db):
    media = media_service.get_media(db, media_id)
    path = media_service.resolve_media_path(request.app.state.settings, media)
    return FileResponse(
        path, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(media.display_name, safe='')}"},
        media_type=mimetypes.guess_type(path.name)[0] or "application/octet-stream",
    )


@router.get("/media/{media_id}/waveform", response_model=WaveformOut)
def waveform(media_id: str, request: Request, db: Db):
    return media_service.read_waveform(db, request.app.state.settings, media_id)
