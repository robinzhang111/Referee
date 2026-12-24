import asyncio
import json
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.db.base import utc_now
from app.db.session import get_db
from app.live.service import LiveIrsService
from app.schemas.live import (
    LiveClipList, LiveClipOut, LiveDevicesOut, LiveDismissOut, LiveStartIn, LiveStatusOut, LiveTriggerIn,
)


router = APIRouter(prefix="/live", tags=["live"])
HEARTBEAT_SEC = 15


def _live_service(request: Request) -> LiveIrsService:
    return request.app.state.live_service


LiveService = Annotated[LiveIrsService, Depends(_live_service)]
Db = Annotated[Session, Depends(get_db)]


@router.get("/status")
def status(service: LiveService) -> LiveStatusOut:
    return service.status()


@router.get("/devices")
def devices(service: LiveService) -> LiveDevicesOut:
    return service.devices()


@router.post("/start")
def start(payload: LiveStartIn, service: LiveService, db: Db) -> LiveStatusOut:
    return service.start(db, payload)


@router.post("/stop")
def stop(service: LiveService) -> LiveStatusOut:
    return service.stop()


@router.post("/trigger")
def trigger(payload: LiveTriggerIn, service: LiveService, db: Db) -> LiveClipOut:
    return service.trigger(db, payload)


@router.get("/clips")
def list_clips(service: LiveService, db: Db, match_id: str | None = None) -> LiveClipList:
    return service.list_clips(db, match_id)


@router.post("/clips/{clip_id}/dismiss")
def dismiss_clip(clip_id: str, service: LiveService, db: Db) -> LiveDismissOut:
    return service.dismiss_clip(db, clip_id)


@router.get("/events")
async def events(service: LiveService):
    async def stream():
        queue = await run_in_threadpool(service.subscribe, asyncio.get_running_loop())
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SEC)
                except TimeoutError:
                    item = ("heartbeat", {"ts": utc_now().isoformat()})
                if item is None:
                    return
                event, data = item
                yield f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, allow_nan=False)}\n\n"
        finally:
            service.unsubscribe(queue)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

