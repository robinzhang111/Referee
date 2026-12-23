import asyncio
import json
from queue import Empty
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.detectors import default_registry
from app.schemas.analysis import (
    AnalysisRunCreateIn, AnalysisRunList, AnalysisRunOut, DetectorList, EventStatus,
    RefineBoundariesIn, TargetedSearchIn, TargetedSearchOut, WhistleBatchDismissIn,
    WhistleBatchDismissOut, WhistleEventCreateIn,
    WhistleEventList, WhistleEventOut, WhistleEventUpdateIn,
)
from app.services import analysis_service
from app.services.pipeline_defaults_service import reporting_end_infos


router = APIRouter(tags=["analysis"])
Db = Annotated[Session, Depends(get_db, scope="function")]


@router.get("/detectors", response_model=DetectorList)
def detectors():
    return {"whistle": default_registry.list("whistle"),
            "possession": default_registry.list("possession"),
            "reporting_end": reporting_end_infos()}


@router.post("/media/{media_id}/targeted-whistle-search", response_model=TargetedSearchOut, status_code=201)
def targeted_search(media_id: str, payload: TargetedSearchIn, request: Request, db: Db):
    return analysis_service.targeted_search(db, request.app.state.settings, media_id, payload)


@router.post("/media/{media_id}/refine-boundaries", response_model=AnalysisRunOut, status_code=202)
def refine_boundaries(media_id: str, payload: RefineBoundariesIn, request: Request, db: Db):
    state = request.app.state
    return analysis_service.submit_refinement(db, state.settings, state.task_runner,
                                              state.session_factory, media_id, payload)


@router.post("/media/{media_id}/analysis-runs", response_model=AnalysisRunOut, status_code=202)
def submit_analysis(media_id: str, payload: AnalysisRunCreateIn, request: Request, db: Db):
    state = request.app.state
    return analysis_service.submit_analysis(db, state.settings, state.task_runner,
                                            state.session_factory, media_id, payload)


@router.get("/media/{media_id}/analysis-runs", response_model=AnalysisRunList)
def list_runs(media_id: str, db: Db):
    return analysis_service.list_runs(db, media_id)


@router.get("/analysis-runs/{run_id}", response_model=AnalysisRunOut)
def get_run(run_id: str, db: Db):
    return analysis_service.get_run(db, run_id)


@router.get("/analysis-runs/{run_id}/events-stream")
def events_stream(run_id: str, request: Request, db: Db):
    analysis_service.get_run(db, run_id)
    state = request.app.state

    async def events():
        # Subscribe before reading the DB to close the completion/subscription race.
        with state.task_runner.subscribe(run_id) as inbox:
            with state.session_factory() as session:
                snapshot = analysis_service.run_snapshot(session, run_id)
            yield "data: " + json.dumps(snapshot, ensure_ascii=False, allow_nan=False) + "\n\n"
            if snapshot["status"] in ("completed", "failed"):
                return
            progress = snapshot["progress"]
            status = snapshot["status"]
            while True:
                try:
                    event = await asyncio.to_thread(inbox.get, True, 1.0)
                except Empty:
                    yield ": keep-alive\n\n"
                    continue
                if event["status"] == "queued" and status != "queued":
                    continue
                if event["progress"] < progress and event["status"] not in ("completed", "failed"):
                    continue
                progress = event["progress"]
                status = event["status"]
                yield "data: " + json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n\n"
                if event["status"] in ("completed", "failed"):
                    return

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/media/{media_id}/whistle-events", response_model=WhistleEventList)
def list_events(media_id: str, db: Db, run_id: str | None = None, status: EventStatus | None = None):
    return analysis_service.list_events(db, media_id, run_id, status)


@router.post("/media/{media_id}/whistle-events", response_model=WhistleEventOut, status_code=201)
def create_event(media_id: str, payload: WhistleEventCreateIn, request: Request, db: Db):
    return analysis_service.create_manual_event(db, request.app.state.settings, media_id, payload)


@router.post("/whistle-events/batch-dismiss", response_model=WhistleBatchDismissOut)
def batch_dismiss(payload: WhistleBatchDismissIn, request: Request, db: Db):
    return analysis_service.batch_dismiss(db, request.app.state.settings, payload.event_ids)


@router.patch("/whistle-events/{event_id}", response_model=WhistleEventOut)
def update_event(event_id: str, payload: WhistleEventUpdateIn, request: Request, db: Db):
    return analysis_service.update_event(db, request.app.state.settings, event_id, payload)
