import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from importlib.util import find_spec
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.db.models import Clip, Review
from app.eval_harness.badcase import mine_badcases
from app.eval_harness.dataset import load_benchmark_samples
from app.eval_harness.evolve import run_evaluation
from app.eval_harness.metrics import aggregate_metrics, sample_metrics
from app.eval_harness.store import RunStore


RULES = {"FIBA-33.7"}
BASE = {"strategy_id": "base"}
DENSE = {"strategy_id": "dense", "sample_fps": 2, "prompt_version": "v2_rule_grounded",
         "max_tool_steps": 6, "rag_top_k": 4}


def _trace(**changes):
    return dict(trace_id="trace", strategy_id="base", predicted_call="illegal_screen",
                suggested_start_sec=0, suggested_end_sec=10, confidence=0.9, status="completed",
                steps=[], cited_rules=[{"rule_id": "FIBA-33.7"}], total_latency_ms=30,
                estimated_tokens=500) | changes


def test_metrics_and_badcases():
    samples, _ = load_benchmark_samples("builtin")
    assert len(samples) >= 8 and sum(s["is_critical"] for s in samples) >= 3
    samples = [dict(samples[0], sample_id=str(i), gt_start_sec=0, gt_end_sec=10) for i in range(3)]
    traces = [
        _trace(steps=[{"status": "error"}], predicted_call="other", confidence=0.54,
               suggested_start_sec=2, suggested_end_sec=8, cited_rules=[{"rule_id": "unknown"}]),
        _trace(cited_rules=[], suggested_start_sec=1.5, confidence=0.55),
        _trace(suggested_start_sec=10, suggested_end_sec=12, status="fallback"),
    ]
    scores = [sample_metrics(s, t, RULES) for s, t in zip(samples, traces)]
    assert scores[0]["mean_iou"] == 0.6
    assert scores[2]["mean_iou"] == 0
    assert aggregate_metrics(scores) == pytest.approx(dict(
        mae_start_sec=13.5 / 3, mae_end_sec=4 / 3, mean_iou=1.45 / 3, call_f1=2 / 3,
        rule_grounding_rate=1 / 3, avg_latency_ms=30, avg_tokens=500,
    ))
    assert not any(aggregate_metrics([]).values())
    summary, cases = mine_badcases(samples, traces, scores)
    assert cases[0]["failure_modes"] == [
        "tool_timeout_or_error", "rule_hallucination", "call_misclassification",
        "boundary_drift_start", "boundary_drift_end", "low_confidence_fallback",
    ]
    assert cases[0]["primary_mode"] == "tool_timeout_or_error"
    assert cases[1]["failure_modes"] == ["rule_hallucination"]
    assert summary["total_badcases"] == 3
    assert [stat["count"] for stat in summary["failure_modes"]] == [2, 2, 2, 2, 1, 1]


def test_dataset_export(db_session, populated_graph):
    graph = populated_graph
    graph["reviews"][0].summary = "进攻方走步"
    db_session.flush()
    rows, source = load_benchmark_samples("db", db=db_session)
    assert source == "db" and len(rows) == 1
    assert rows[0]["gt_call"] == "traveling"
    assert rows[0]["whistle_time_sec"] == graph["events"][0].whistle_time_sec
    assert load_benchmark_samples("builtin_or_db", db=db_session)[1] == "builtin"
    for review in graph["reviews"][1:]:
        review.review_status = "reviewed"
    clip = Clip(match_id=graph["match"].id, media_id=graph["media"].id, start_sec=1, end_sec=5)
    db_session.add(clip)
    db_session.flush()
    db_session.add(Review(clip_id=clip.id, summary="非法掩护", review_status="reviewed"))
    db_session.flush()
    exported, source = load_benchmark_samples("builtin_or_db", db=db_session)
    assert source == "db" and len(exported) == 4
    assert any(row["clip_id"] == clip.id and row["is_critical"] for row in exported)
    with pytest.raises(ValueError):
        load_benchmark_samples("custom", custom_samples=[])


def _evaluate(candidate=None, gate=None):
    samples, _ = load_benchmark_samples("builtin")
    calls = {s["clip_id"]: s["gt_call"] for s in samples}

    def analyze(payload):
        assert "gt_call" not in payload
        strategy = payload["strategy"]["strategy_id"]
        first = payload["clip_id"] == samples[0]["clip_id"]
        drift = 2 if strategy == "base" and not first else 0
        if strategy == "regress" and first:
            drift = 2
        return _trace(strategy_id=strategy, predicted_call=calls[payload["clip_id"]],
                      suggested_start_sec=payload["start_sec"] + drift, suggested_end_sec=payload["end_sec"])

    return run_evaluation(dict(baseline_strategy=BASE, candidate_strategy=candidate, gate_config=gate or {}),
                          analyze_fn=analyze, valid_rule_ids=RULES)


def test_promotion_and_regression_gate():
    baseline = _evaluate()
    assert baseline["promotion"]["decision"] == "BASELINE_ONLY"
    assert baseline["candidate_metrics"] is None and baseline["metric_deltas"] is None
    promoted = _evaluate(DENSE)
    assert promoted["promotion"]["decision"] == "PROMOTED"
    assert promoted["metric_deltas"]["mae_start_sec"] < 0
    assert promoted["promotion"]["critical_regression_count"] == 0
    rejected = _evaluate({"strategy_id": "regress"})
    assert rejected["metric_deltas"]["mean_iou"] > 0
    assert rejected["promotion"]["decision"] == "REJECTED"
    assert rejected["promotion"]["regressions"][0]["metric"] == "mean_iou"
    assert _evaluate(BASE, {"min_iou_delta": 0})["promotion"]["decision"] == "REJECTED"
    assert _evaluate(DENSE, {"min_iou_delta": 1})["promotion"]["decision"] == "REJECTED"


def test_critical_regressions_count_samples_once():
    samples, _ = load_benchmark_samples("builtin")
    sample = dict(samples[0], gt_start_sec=0, gt_end_sec=10)
    body = dict(dataset_source="custom", custom_samples=[sample], baseline_strategy=BASE,
                candidate_strategy=DENSE)

    def analyze(payload):
        if payload["strategy"]["strategy_id"] == "base":
            return _trace()
        return _trace(suggested_start_sec=0.5, predicted_call="other", cited_rules=[])

    result = run_evaluation(body, analyze_fn=analyze, valid_rule_ids=RULES)
    report = result["promotion"]
    assert report["critical_regression_count"] == 1
    assert {item["metric"] for item in report["regressions"]} == {"call_f1", "rule_grounding_rate"}
    assert result["metric_deltas"]["mean_iou"] == -0.05


def test_store_concurrent_append(tmp_path):
    path = tmp_path / "eval_harness" / "runs.jsonl"
    run = _evaluate()

    def append(i):
        RunStore(path).append(dict(run, run_id=str(i)))

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(append, range(16)))
    assert {json.loads(line)["run_id"] for line in path.read_text(encoding="utf-8").splitlines()} == set(map(str, range(16)))
    assert RunStore(path).list_runs(2, 1)[1] == 16


@pytest.fixture(params=["stub", "runtime"] if find_spec("app.agent") else ["stub"])
def agent_backend(request, monkeypatch):
    if request.param == "runtime":
        from app.agent import run_agent_analysis

        return run_agent_analysis

    class TraceStore:
        def __init__(self, path):
            self.path = path

        def list_traces(self, limit=50, offset=0, **filters):
            lines = self.path.read_text(encoding="utf-8").splitlines()
            rows = [json.loads(line) for line in reversed(lines)]
            matches = [r for r in rows if all(v is None or r[k] == v for k, v in filters.items())]
            return matches[offset:offset + limit], len(matches)

        def get_trace(self, trace_id):
            return next((row for row in self.list_traces()[0] if row["trace_id"] == trace_id), None)

    def analyze(payload, *, db, settings):
        strategy = payload["strategy"]
        drift = 1 / strategy["sample_fps"]
        trace = _trace(
            trace_id=uuid4().hex, clip_id=payload["clip_id"], media_id=payload["media_id"],
            event_id=payload["event_id"], backend_mode="mock", strategy_id=strategy["strategy_id"],
            suggested_start_sec=payload["start_sec"] + drift, suggested_end_sec=payload["end_sec"],
            predicted_call_label="非法掩护", reasoning_zh="接触时仍在移动",
            cited_rules=[dict(rule_id="FIBA-33.7", article_no="33.7", title="掩护",
                              category="犯规", score=1, snippet="非法掩护")] if strategy["rag_top_k"] else [],
            steps=[dict(step_index=1, tool_name="sample_frames", args_summary="", result_summary="",
                        latency_ms=1, estimated_tokens=5, retries=0, status="ok", error_code=None)],
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        path = settings.data_dir / "agent_traces" / "traces.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(trace) + "\n")
        return trace

    monkeypatch.setitem(sys.modules, "app.agent", SimpleNamespace(
        TraceStore=TraceStore, run_agent_analysis=analyze,
        FibaRuleRag=lambda: SimpleNamespace(all_rule_ids=lambda: RULES),
    ))
    return analyze


def test_agent_api(client, populated_graph, tmp_path, agent_backend):
    clip = populated_graph["clips"][0]
    response = client.post("/api/agent/analyze-clip", json={"clip_id": clip.id, "query_hint": "非法掩护"})
    assert response.status_code == 200, response.text
    trace = response.json()
    assert trace["media_id"] == clip.media_id and trace["event_id"] == clip.whistle_event_id
    assert trace["predicted_call"] == "illegal_screen"
    assert trace["steps"] and trace["cited_rules"]
    assert (tmp_path / "data/agent_traces/traces.jsonl").exists()
    url = "/api/agent/traces"
    filters = dict(clip_id=clip.id, strategy_id=trace["strategy_id"], status=trace["status"])
    page = client.get(url, params=filters).json()
    assert page["total"] == 1 and page["items"][0]["step_count"] == len(trace["steps"])
    assert page["items"][0]["cited_rule_ids"] == [r["rule_id"] for r in trace["cited_rules"]]
    assert client.get(url, params={"strategy_id": "missing"}).json()["total"] == 0
    assert client.get(url + "/" + trace["trace_id"]).json() == trace
    direct = dict(media_id="m", start_sec=0, end_sec=3, query_hint="走步")
    assert client.post("/api/agent/analyze-clip", json=direct).status_code == 200


def test_eval_api(client, tmp_path, agent_backend):
    url = "/api/eval-harness/runs"
    assert client.get(url).json() == {"items": [], "total": 0}
    body = dict(dataset_source="builtin", baseline_strategy=dict(BASE, rag_top_k=0))
    response = client.post("/api/eval-harness/run", json=body)
    assert response.status_code == 200, response.text
    baseline = response.json()
    assert baseline["promotion"]["decision"] == "BASELINE_ONLY"
    assert baseline["badcase_summary"]["total_badcases"] == baseline["sample_count"]
    assert client.get("/api/agent/traces/" + baseline["badcases"][0]["trace_id"]).status_code == 200
    result = client.post("/api/eval-harness/run", json=dict(body, candidate_strategy=DENSE)).json()
    assert result["promotion"]["decision"] == "PROMOTED"
    assert result["metric_deltas"]["mean_iou"] > 0
    assert client.get(url + "/" + result["run_id"]).json() == result
    page = client.get(url + "?limit=1&offset=1").json()
    assert page["total"] == 2 and page["items"][0]["run_id"] == baseline["run_id"]
    path = tmp_path / "data/eval_harness/runs.jsonl"
    assert [json.loads(row) for row in path.read_text(encoding="utf-8").splitlines()] == [baseline, result]
    samples, _ = load_benchmark_samples("builtin")
    custom = dict(body, dataset_source="custom", custom_samples=samples[:1])
    assert client.post("/api/eval-harness/run", json=custom).json()["sample_count"] == 1


def test_api_errors(client):
    for url in ("/api/agent/traces", "/api/eval-harness/runs"):
        assert client.get(url + "/unknown").status_code == 404
        for query in ("limit=0", "limit=201", "offset=-1"):
            assert client.get(url + "?" + query).status_code == 422
    analyze = "/api/agent/analyze-clip"
    assert client.post(analyze, json={"clip_id": "missing"}).status_code == 404
    for payload in ({}, {"media_id": "m"}, {"media_id": "m", "start_sec": 2, "end_sec": 1}):
        assert client.post(analyze, json=payload).status_code == 422
    for source in ("db", "custom", "invalid"):
        response = client.post("/api/eval-harness/run", json=dict(dataset_source=source, baseline_strategy=BASE))
        assert response.status_code == 422
