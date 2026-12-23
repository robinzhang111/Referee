from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.media import RangeNotSatisfiableError, parse_byte_range
from app.schemas.clip import (
    ClipBatchDeleteOut, ClipBatchIn, ClipBatchOut, ClipCreateIn, ClipKeyframeList, ClipKeyframeOut,
    ClipList, ClipMergeIn, ClipOut, ClipRecutIn, ClipRecutOut, ClipSelection, ClipWithReviewOut,
)
from app.services import clip_service, review_service
from app.services.media_service import file_path, iter_file_range


router = APIRouter(tags=["clips"])
Db = Annotated[Session, Depends(get_db, scope="function")]


@router.post("/clips", response_model=ClipOut, status_code=201)
def create_clip(payload: ClipCreateIn, request: Request, db: Db):
    return clip_service.create_clip(db, request.app.state.settings, payload)


@router.post("/clips/batch", response_model=ClipBatchOut, status_code=202)
def batch_clips(payload: ClipBatchIn, request: Request, db: Db):
    state = request.app.state
    return clip_service.submit_batch(db, state.settings, state.task_runner, state.session_factory, payload)


@router.post("/clips/merge", response_model=ClipOut, status_code=201)
def merge_clips(payload: ClipMergeIn, request: Request, db: Db):
    return clip_service.merge_clips(db, request.app.state.settings, payload)


@router.get("/matches/{match_id}/clips", response_model=ClipList)
def list_clips(match_id: str, db: Db):
    return clip_service.list_clips(db, match_id)


@router.post("/clips/batch-delete", response_model=ClipBatchDeleteOut)
def batch_delete(payload: ClipSelection, request: Request, db: Db):
    return clip_service.delete_batch(db, request.app.state.settings, payload.clip_ids)


@router.get("/clips/{clip_id}", response_model=ClipWithReviewOut)
def get_clip(clip_id: str, db: Db):
    clip = clip_service.get_clip(db, clip_id)
    review = review_service.outputs_for_clips(db, [clip_id]).get(clip_id)
    return clip_service.output(clip, with_review=True, review=review)


@router.delete("/clips/{clip_id}", status_code=204)
def delete_clip(clip_id: str, request: Request, db: Db):
    clip_service.delete_clip(db, request.app.state.settings, clip_id)
    return Response(status_code=204)


@router.patch("/clips/{clip_id}/recut", response_model=ClipRecutOut)
def recut_clip(clip_id: str, payload: ClipRecutIn, request: Request, db: Db):
    return clip_service.recut_clip(db, request.app.state.settings, clip_id, payload)


@router.get("/clips/{clip_id}/keyframes", response_model=ClipKeyframeList)
def list_keyframes(clip_id: str, db: Db):
    return clip_service.list_keyframes(db, clip_id)


@router.post("/clips/{clip_id}/keyframes", response_model=ClipKeyframeOut, status_code=201)
def create_keyframe(clip_id: str, request: Request, db: Db, image: Annotated[UploadFile, File()],
                    frame_sec: Annotated[float, Form(ge=0, allow_inf_nan=False)],
                    caption: Annotated[str, Form()] = ""):
    return clip_service.create_keyframe(db, request.app.state.settings, clip_id, frame_sec, caption, image.file)


@router.get("/clips/{clip_id}/keyframes/{keyframe_id}/image")
def keyframe_image(clip_id: str, keyframe_id: str, request: Request, db: Db):
    path, media_type = clip_service.keyframe_image(db, request.app.state.settings, clip_id, keyframe_id)
    return FileResponse(path, media_type=media_type)


@router.delete("/clips/{clip_id}/keyframes/{keyframe_id}", status_code=204)
def delete_keyframe(clip_id: str, keyframe_id: str, request: Request, db: Db):
    clip_service.delete_keyframe(db, request.app.state.settings, clip_id, keyframe_id)
    return Response(status_code=204)


@router.get("/clips/{clip_id}/stream")
def stream_clip(clip_id: str, request: Request, db: Db):
    clip = clip_service.get_clip(db, clip_id)
    path = file_path(request.app.state.settings, clip.relative_path)
    if not path.is_file():
        raise HTTPException(404, "片段文件不存在")
    total = path.stat().st_size
    headers = {"Accept-Ranges": "bytes"}
    try:
        bounds = parse_byte_range(request.headers.get("range"), total)
    except RangeNotSatisfiableError as error:
        raise HTTPException(416, "无效的字节范围",
                            headers=headers | {"Content-Range": f"bytes */{total}"}) from error
    start, end = bounds if bounds is not None else (0, total - 1)
    headers["Content-Length"] = str(end - start + 1)
    if bounds is not None:
        headers["Content-Range"] = f"bytes {start}-{end}/{total}"

    return StreamingResponse(iter_file_range(path, start, end), status_code=206 if bounds is not None else 200,
                             headers=headers, media_type="video/mp4")


@router.get("/clips/{clip_id}/download")
def download_clip(clip_id: str, request: Request, db: Db):
    clip = clip_service.get_clip(db, clip_id)
    path = file_path(request.app.state.settings, clip.relative_path)
    if not path.is_file():
        raise HTTPException(404, "片段文件不存在")
    return FileResponse(path, media_type="video/mp4", filename=clip_service.clip_filename(clip.relative_path))


@router.get("/clips/{clip_id}/thumbnail")
def thumbnail(clip_id: str, request: Request, db: Db):
    clip = clip_service.get_clip(db, clip_id)
    path = file_path(request.app.state.settings, clip.thumbnail_path)
    if not path.is_file():
        raise HTTPException(404, "缩略图不存在")
    return FileResponse(path, media_type="image/jpeg")
