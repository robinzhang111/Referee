from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.db.models import Clip, WhistleEvent
from app.db.session import get_db
from app.eval_harness.evolve import run_evaluation
from app.eval_harness.store import RunStore
from app.schemas.agent_eval import (
    AgentAnalyzeRequest, AgentAnalyzeResponse, AgentRunStatus, AgentTraceListResponse,
    EvalHarnessRunDetail, EvalHarnessRunListResponse, EvalHarnessRunRequest,
)


router = APIRouter()


def _traces(request: Request):
    from app.agent import TraceStore

    return TraceStore(request.app.state.settings.data_dir / "agent_traces" / "traces.jsonl")


def _runs(request: Request):
    return RunStore(request.app.state.settings.data_dir / "eval_harness" / "runs.jsonl")


@router.post("/agent/analyze-clip", response_model=AgentAnalyzeResponse)
def analyze_clip(body: AgentAnalyzeRequest, request: Request, db: Session = Depends(get_db)):
    payload = body.model_dump()
    if body.clip_id:
        clip = db.get(Clip, body.clip_id)
        if clip is None and not body.media_id:
            raise HTTPException(404, "片段不存在")
        if clip is not None:
            event = db.get(WhistleEvent, clip.whistle_event_id) if clip.whistle_event_id else None
            defaults = dict(media_id=clip.media_id, event_id=clip.whistle_event_id,
                            start_sec=clip.start_sec, end_sec=clip.end_sec,
                            whistle_time_sec=event.whistle_time_sec if event else None)
            for key, value in defaults.items():
                if payload[key] is None:
                    payload[key] = value
    if payload["start_sec"] is None or payload["end_sec"] is None or payload["start_sec"] >= payload["end_sec"]:
        raise HTTPException(422, "请提供有效媒体区间")
    from app.agent import run_agent_analysis

    return run_agent_analysis(payload, db=db, settings=request.app.state.settings)


@router.get("/agent/traces", response_model=AgentTraceListResponse)
def list_traces(request: Request, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                clip_id: str | None = None, strategy_id: str | None = None, status: AgentRunStatus | None = None):
    items, total = _traces(request).list_traces(limit=limit, offset=offset, clip_id=clip_id,
                                               strategy_id=strategy_id, status=status)
    return dict(items=[dict(row, step_count=len(row["steps"]),
                            cited_rule_ids=[rule["rule_id"] for rule in row["cited_rules"]])
                       for row in items], total=total)


@router.get("/agent/traces/{trace_id}", response_model=AgentAnalyzeResponse)
def get_trace(trace_id: str, request: Request):
    trace = _traces(request).get_trace(trace_id)
    if trace is None:
        raise HTTPException(404, "研判记录不存在")
    return trace


@router.post("/eval-harness/run", response_model=EvalHarnessRunDetail)
def run_harness(body: EvalHarnessRunRequest, request: Request, db: Session = Depends(get_db)):
    try:
        result = run_evaluation(body, db=db, settings=request.app.state.settings)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _runs(request).append(EvalHarnessRunDetail.model_validate(result).model_dump())


@router.get("/eval-harness/runs", response_model=EvalHarnessRunListResponse)
def list_runs(request: Request, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    items, total = _runs(request).list_runs(limit, offset)
    return dict(items=items, total=total)


@router.get("/eval-harness/runs/{run_id}", response_model=EvalHarnessRunDetail)
def get_run(run_id: str, request: Request):
    run = _runs(request).get_run(run_id)
    if run is None:
        raise HTTPException(404, "评测记录不存在")
    return run
