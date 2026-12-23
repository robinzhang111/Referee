from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.db.base import new_id
from app.db.session import get_db
from app.media import write_stream_atomic
from app.schemas.review import CallResult, ReviewStatus, StartSource
from app.services import report_service
from app.services.media_service import file_path


router = APIRouter(tags=["reports"])
Db = Annotated[Session, Depends(get_db, scope="function")]


def _response(settings, content, filename, download):
    if download:
        target = file_path(settings, f"导出文件/{new_id()}_{filename}")
        write_stream_atomic((content.encode("utf-8"),), target)
    disposition = "attachment" if download else "inline"
    return HTMLResponse(content, headers={
        "Content-Disposition": f"{disposition}; filename=\"review-report.html\"; filename*=UTF-8''{quote(filename)}",
        "X-Content-Type-Options": "nosniff",
    })


@router.get("/matches/{match_id}/report", response_class=HTMLResponse)
def match_report(match_id: str, request: Request, db: Db, download: bool = False):
    content, filename = report_service.match_report(db, request.app.state.settings, match_id)
    return _response(request.app.state.settings, content, filename, download)


@router.get("/export/report", response_class=HTMLResponse)
def export_report(
    request: Request, db: Db, q: str | None = None, match_id: str | None = None,
    referee_id: str | None = None, tag_id: str | None = None, group_name: str | None = None,
    review_status: ReviewStatus | None = None, call_result: CallResult | None = None,
    start_source: StartSource | None = None, download: bool = False,
):
    content, filename = report_service.export_report(
        db, request.app.state.settings, q=q, match_id=match_id, referee_id=referee_id,
        tag_id=tag_id, group_name=group_name, review_status=review_status,
        call_result=call_result, start_source=start_source,
    )
    return _response(request.app.state.settings, content, filename, download)
