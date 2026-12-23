from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from app.db.session import get_db
from app.schemas.review import (
    CallResult, ReviewBatchIn, ReviewBatchOut, ReviewInput, ReviewOut, ReviewRevisionList, ReviewStatus,
    SearchResultOut, StartSource,
)
from app.services import review_service


router = APIRouter(tags=["reviews"])
Db = Annotated[Session, Depends(get_db, scope="function")]


@router.post("/reviews/batch", response_model=ReviewBatchOut)
def batch_review(payload: ReviewBatchIn, db: Db):
    return review_service.save_batch(db, payload)


@router.get("/clips/{clip_id}/review", response_model=ReviewOut)
def get_review(clip_id: str, db: Db):
    return review_service.get_review(db, clip_id)


@router.put("/clips/{clip_id}/review", response_model=ReviewOut)
def save_review(clip_id: str, payload: ReviewInput, db: Db):
    return review_service.save_review(db, clip_id, payload)


@router.get("/clips/{clip_id}/review/revisions", response_model=ReviewRevisionList)
def list_revisions(clip_id: str, db: Db):
    return review_service.list_revisions(db, clip_id)


@router.get("/search/clips", response_model=SearchResultOut)
def search_clips(
    db: Db, q: str | None = None, match_id: str | None = None, referee_id: str | None = None,
    tag_id: str | None = None, group_name: str | None = None, review_status: ReviewStatus | None = None,
    call_result: CallResult | None = None, start_source: StartSource | None = None,
    page: Annotated[int, Query(ge=1)] = 1, page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    return review_service.search_clips(
        db, q=q, match_id=match_id, referee_id=referee_id, tag_id=tag_id, group_name=group_name,
        review_status=review_status, call_result=call_result, start_source=start_source,
        page=page, page_size=page_size,
    )


@router.get("/export/reviews")
def export_reviews(db: Db, format: Literal["json", "csv"] = "json", match_id: str | None = None,
                   tag_id: str | None = None, review_status: ReviewStatus | None = None):
    content = review_service.export_reviews(db, format, match_id=match_id, tag_id=tag_id,
                                            review_status=review_status)
    return Response(content=content, media_type="application/json" if format == "json" else "text/csv",
                    headers={"Content-Disposition": f'attachment; filename="reviews.{format}"'})


@router.get("/export/package")
def export_package(
    request: Request, db: Db, q: str | None = None, match_id: str | None = None,
    referee_id: str | None = None, tag_id: str | None = None, group_name: str | None = None,
    review_status: ReviewStatus | None = None, call_result: CallResult | None = None,
    start_source: StartSource | None = None,
):
    package, size = review_service.export_package(
        db, request.app.state.settings, q=q, match_id=match_id, referee_id=referee_id,
        tag_id=tag_id, group_name=group_name, review_status=review_status,
        call_result=call_result, start_source=start_source,
    )

    def chunks():
        with package:
            yield from iter(lambda: package.read(1024 * 1024), b"")

    filename = quote("复盘教学包.zip")
    return StreamingResponse(chunks(), media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="review-package.zip"; filename*=UTF-8\'\'{filename}',
        "Content-Length": str(size),
    }, background=BackgroundTask(package.close))
