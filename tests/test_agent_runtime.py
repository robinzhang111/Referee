import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.agent import (
    CALL_CATEGORY_LABELS, AgentRunner, FibaRuleRag, TraceStore, get_whistle_acoustic_meta,
    run_agent_analysis, sample_frames, search_fiba_rules, zoom_contact_region,
)

PAYLOAD = dict(clip_id="c", media_id="m", start_sec=8., end_sec=23., whistle_time_sec=20.,
               query_hint="进攻队员移动掩护撞倒防守队员")


@pytest.mark.parametrize("hint,number", [("走步", "25"), ("移动掩护", "33.7"), ("违体", "37"),
                                         ("圆柱体", "33.1"), ("干扰球", "31")])
def test_rag(hint, number):
    rag = FibaRuleRag()
    hits = rag.search(hint)
    assert len(rag.all_rule_ids()) >= 18
    assert rag.has_rule("FIBA-" + number) and not rag.has_rule("FIBA-999")
    assert "FIBA-" + number in [hit["rule_id"] for hit in hits]
    assert hits == sorted(hits, key=lambda h: -h["score"])
    assert hits[0]["key_criteria"] and hits[0]["snippet"]
    assert rag.search(hint, 0) == rag.search(hint, -1) == []


def test_embedding_hook():
    rag = FibaRuleRag(embed_fn=lambda text: [float("罚球" in text), 1.])
    assert rag.search("罚球", 1)[0]["rule_id"] == "FIBA-43"
    assert rag.search("FIBA-33.9")[0]["rule_id"] == "FIBA-33.9"


def test_offline_tools(tmp_path, settings):
    assert settings.data_dir == tmp_path / "data"
    sample = sample_frames("missing", 1, 2, 10, settings=settings)
    assert sample == sample_frames("missing", 1, 2, 10)
    assert [f["timestamp_sec"] for f in sample["data"]["frames"]] == [1 + i / 10 for i in range(10)]
    assert len(sample_frames("m", 0, 10, .1)["data"]["frames"]) == 1
    assert zoom_contact_region("m", 0, [0, 0, 1, 1])["data"]["width_ratio"] == 1
    assert get_whistle_acoustic_meta(None)["data"]["source"] == "fallback"
    assert search_fiba_rules("走步", 1)["data"]["rules"][0]["rule_id"] == "FIBA-25"
    assert search_fiba_rules("走步", 0)["data"]["rules"] == []


@pytest.mark.parametrize("tool,args", [
    (sample_frames, ("m", 2, 2)), (sample_frames, ("m", -1, 2)),
    (sample_frames, ("m", 0, 2, .09)), (sample_frames, ("m", 0, 2, 10.1)),
    (sample_frames, ("m", 0, 2, True)), (sample_frames, ("m", 0, float("inf"))),
    (zoom_contact_region, ("m", 0, [0, 0, 1])), (zoom_contact_region, ("m", 0, [0, 0, 1, 2])),
    (zoom_contact_region, ("m", 0, [0, 1, 1, 1])), (zoom_contact_region, ("m", 0, [1, 0, 0, 1])),
    (zoom_contact_region, ("m", 0, [0, 0, "1", 1])), (get_whistle_acoustic_meta, (False,)),
    (search_fiba_rules, (" ",)), (search_fiba_rules, ("走步", 1.5)),
])
def test_invalid_tools(tool, args):
    result = tool(*args)
    assert not result["ok"] and result["error_code"] == "INVALID_ARGS"
    assert result["data"] == {} and result["error_message"]


def test_clip_and_whistle(db_session, populated_graph):
    clip = populated_graph["clips"][0]
    event = populated_graph["events"][0]
    event.evidence_json = '{"peak": 1}'
    event.confidence = .87
    meta = get_whistle_acoustic_meta(event.id, db=db_session)["data"]
    assert meta == dict(source="db", whistle_time_sec=20., confidence=.87, start_source="fallback",
                        end_source="fallback", evidence={"peak": 1})
    assert get_whistle_acoustic_meta("absent", db=db_session, fallback_whistle_sec=5)["data"]["whistle_time_sec"] == 5
    result = run_agent_analysis({"clip_id": clip.id, "query_hint": "走步"}, db=db_session)
    assert result["event_id"] == event.id and result["media_id"] == clip.media_id
    assert result["predicted_call"] == "traveling"


def test_mock_strategy(settings):
    runner = AgentRunner(settings=settings)

    def run(**strategy):
        return runner.run(PAYLOAD | {"strategy": strategy})

    base = run()
    assert base["status"] == "completed" and base["predicted_call"] == "illegal_screen"
    assert base["predicted_call_label"] == CALL_CATEGORY_LABELS["illegal_screen"]
    assert [s["tool_name"] for s in base["steps"]] == [
        "get_whistle_acoustic_meta", "sample_frames", "zoom_contact_region", "search_fiba_rules"]
    assert all(s["status"] == "ok" for s in base["steps"])
    repeat = run()
    assert all(base[k] == repeat[k] for k in base if k not in ("trace_id", "created_at"))
    for better in (run(sample_fps=2), run(prompt_version="v2_rule_grounded")):
        assert 8 <= better["suggested_start_sec"] < base["suggested_start_sec"]
        assert base["suggested_end_sec"] < better["suggested_end_sec"] <= 23
        assert better["total_latency_ms"] > base["total_latency_ms"]
        assert better["estimated_tokens"] > base["estimated_tokens"]
        assert better["cited_rules"][0]["rule_id"] == "FIBA-33.7"
    short = run(max_tool_steps=2)
    assert len(short["steps"]) == 2 and short["confidence"] < .55
    for result in (short, run(rag_top_k=0)):
        assert result["status"] == "fallback" and not result["cited_rules"]
    assert len(run(rag_top_k=1)["cited_rules"]) == 1
    assert runner.trace_store.get_trace(base["trace_id"]) == base


def test_trace_store(tmp_path):
    path = tmp_path / "nested" / "traces.jsonl"
    store = TraceStore(path)
    assert store.list_traces() == ([], 0)
    path.parent.mkdir()
    path.write_bytes(b'\nnull\n{}\n\xff\n{broken')
    rows = [dict(trace_id=str(i), created_at=f"2026-01-01T00:00:{i:02}+00:00",
                 clip_id=str(i % 2), strategy_id=str(i % 3), status="完成") for i in range(30)]
    with ThreadPoolExecutor(6) as pool:
        assert list(pool.map(lambda row: TraceStore(path).append(row), reversed(rows))) == rows[::-1]
    assert store.list_traces(limit=2, offset=1) == (rows[28:26:-1], 30)
    assert store.list_traces(clip_id="0", strategy_id="1", status="完成") == (rows[4::6][::-1], 5)
    assert store.list_traces(status="failed") == ([], 0)
    assert store.get_trace("1") == rows[1] and store.get_trace("missing") is None


@pytest.mark.parametrize("ids,status", [(["FIBA-33.7"], "completed"), (["FIBA-33.7", "FIBA-999"], "fallback")])
def test_vlm_round_trip(monkeypatch, settings, caplog, ids, status):
    secret = "test-secret-123"
    monkeypatch.setenv("VLM_API_KEY", secret)
    monkeypatch.setenv("VLM_MODEL", "test-model")
    monkeypatch.setenv("VLM_BASE_URL", "https://example.test/v1/")
    requests = []

    def send(request, timeout):
        body = json.loads(request.data)
        requests.append(body)
        assert request.full_url == "https://example.test/v1/chat/completions"
        assert request.get_header("Authorization") == "Bearer " + secret
        assert body["model"] == "test-model" and len(body["tools"]) == 4
        if len(requests) == 1:
            function = dict(name="search_fiba_rules", arguments=json.dumps(dict(query="掩护", top_k=1)))
            message = dict(role="assistant", content=None, tool_calls=[dict(id="tc", type="function", function=function)])
        else:
            tool = body["messages"][-1]
            assert tool["role"] == "tool" and tool["tool_call_id"] == "tc"
            assert json.loads(tool["content"])["data"]["rules"][0]["rule_id"] == "FIBA-33.7"
            answer = dict(predicted_call="illegal_screen", suggested_start_sec=9, suggested_end_sec=22,
                          confidence=.88, reasoning_zh="移动掩护 " + secret, cited_rule_ids=ids)
            message = dict(role="assistant", content=json.dumps(answer))
        return {"choices": [{"message": message}]}

    result = run_agent_analysis(PAYLOAD | {"backend_mode": "vlm"}, settings=settings, http_send=send)
    assert len(requests) == 2 and result["status"] == status
    assert result["suggested_start_sec"] == 9 and result["confidence"] == .88
    assert [r["rule_id"] for r in result["cited_rules"]] == ["FIBA-33.7"]
    assert result["steps"][0]["tool_name"] == "search_fiba_rules"
    path = settings.data_dir / "agent_traces" / "traces.jsonl"
    assert TraceStore(path).get_trace(result["trace_id"]) == result
    assert secret not in caplog.text + str(result) + path.read_text(encoding="utf-8")


def test_vlm_errors(monkeypatch, tmp_path, caplog):
    secret = "secret-must-stay-private"
    monkeypatch.delenv("VLM_API_KEY", raising=False)

    def fail(request, timeout):
        raise RuntimeError(secret)

    payload = PAYLOAD | {"backend_mode": "vlm"}
    missing = run_agent_analysis(payload, http_send=fail)
    assert missing["steps"][-1]["error_code"] == "VLM_KEY_MISSING"
    monkeypatch.setenv("VLM_API_KEY", secret)
    failed = run_agent_analysis(payload, http_send=fail)
    assert failed["status"] == "fallback" and failed["steps"][-1]["status"] == "error"
    assert failed["steps"][-1]["error_code"] == "VLM_REQUEST_FAILED"
    path = tmp_path / "data" / "agent_traces" / "traces.jsonl"
    assert secret not in caplog.text + str(failed) + path.read_text(encoding="utf-8")
