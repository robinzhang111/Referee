import json
import math
import os
import re
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit
from urllib.request import Request
from uuid import uuid4

from app.config import Settings
from app.db.models import Clip
from app.detectors.vlm_boundary import _send

from .fiba_rag import FibaRuleRag
from .tools import get_whistle_acoustic_meta, sample_frames, search_fiba_rules, zoom_contact_region
from .trace import TraceStore

CALL_CATEGORY_LABELS = {
    "personal_foul": "侵人犯规", "blocking_foul": "阻挡犯规", "charging_foul": "带球撞人",
    "unsportsmanlike_foul": "违体犯规", "traveling": "走步违例", "goaltending": "干扰球违例",
    "illegal_screen": "非法掩护", "out_of_bounds": "出界违例", "no_call": "不宣判/正常对抗", "other": "其他判罚",
}

_HINTS = {
    "no_call": ("33.1", ("正常对抗", "不宣判", "无需宣判", "合法接触", "不吹", "合理对抗", "无犯规")),
    "unsportsmanlike_foul": ("37", ("违体", "违反体育", "粗暴犯规")),
    "illegal_screen": ("33.7", ("掩护", "挡拆")),
    "traveling": ("25", ("走步", "带球走", "中枢脚", "中轴脚")),
    "goaltending": ("31", ("干扰球", "干涉得分", "干扰得分")),
    "out_of_bounds": ("23", ("出界", "踩线")),
    "charging_foul": ("33.8", ("撞人", "进攻犯规", "冲撞")),
    "blocking_foul": ("33.9", ("阻挡", "阻拦")),
    "personal_foul": ("34", ("侵人", "打手", "拉人", "推人", "绊人", "犯规")),
}

_TOOLS = {
    "get_whistle_acoustic_meta": get_whistle_acoustic_meta,
    "sample_frames": sample_frames,
    "zoom_contact_region": zoom_contact_region,
    "search_fiba_rules": search_fiba_rules,
}

# A model can echo a frame back in tool arguments or its final explanation.
_JPEG_DATA = re.compile(r"(?:data:image/jpeg;base64,|/9j/)[A-Za-z0-9+/]+=*")


def _schema(name, description, **fields):
    properties = {k: {"type": v} for k, v in fields.items()}
    if "bbox" in fields:
        properties["bbox"].update(items={"type": "number"}, minItems=4, maxItems=4)
    return dict(type="function", function=dict(name=name, description=description, parameters=dict(
        type="object", properties=properties, required=list(fields), additionalProperties=False)))


_SCHEMAS = [
    _schema("get_whistle_acoustic_meta", "查询本片段哨声", event_id=["string", "null"]),
    _schema("sample_frames", "按时间采样视频概览帧和运动分数", media_id="string", start_sec="number",
            end_sec="number", fps="number"),
    _schema("zoom_contact_region", "按归一化坐标裁剪接触区特写", media_id="string", time_sec="number", bbox="array"),
    _schema("search_fiba_rules", "检索相关篮球规则", query="string", top_k="integer"),
]


def _inputs(payload, db):
    data = payload.copy()
    if db is not None and data.get("clip_id"):
        clip = db.get(Clip, data["clip_id"])
        if clip:
            defaults = dict(media_id=clip.media_id, event_id=clip.whistle_event_id,
                            start_sec=clip.start_sec, end_sec=clip.end_sec)
            data.update({k: v for k, v in defaults.items() if data.get(k) is None})
        elif not data.get("media_id"):
            raise LookupError("找不到片段")
    if not data.get("media_id") or data.get("start_sec") is None or data.get("end_sec") is None:
        raise ValueError("需提供可查询的片段或媒体及起止时间")
    if not 0 <= data["start_sec"] < data["end_sec"] < math.inf:
        raise ValueError("片段时间无效")
    if data.get("whistle_time_sec") is None:
        data["whistle_time_sec"] = max(data["start_sec"], data["end_sec"] - 3)
    return data


def _step(steps, name, args, summary, latency, tokens, error=None):
    steps.append(dict(step_index=len(steps) + 1, tool_name=name,
                      args_summary=json.dumps(args, ensure_ascii=False), result_summary=summary,
                      latency_ms=latency, estimated_tokens=tokens, retries=0,
                      status="error" if error else "ok", error_code=error))


def _mock(data, strategy, invoke):
    hint = data.get("query_hint") or ""
    category, number = next(((call, num) for call, (num, words) in _HINTS.items()
                             if any(w in hint for w in words)), ("other", None))
    grounded = strategy["prompt_version"] == "v2_rule_grounded"
    query = hint or "圆柱体原则"
    if grounded and number:
        query = f"FIBA-{number} {query}"
    start, end = data["start_sec"], data["end_sec"]
    fps = strategy["sample_fps"]
    calls = [
        ("get_whistle_acoustic_meta", dict(event_id=data.get("event_id"))),
        ("sample_frames", dict(media_id=data["media_id"], start_sec=start, end_sec=end, fps=fps)),
        ("zoom_contact_region", dict(media_id=data["media_id"], time_sec=data["whistle_time_sec"],
                                     bbox=[.25, .2, .75, .8])),
        ("search_fiba_rules", dict(query=query, top_k=strategy["rag_top_k"])),
    ]
    rules = []
    success = True
    for name, args in calls[:strategy["max_tool_steps"]]:
        result = invoke(name, args)
        success &= result["ok"]
        if name == "get_whistle_acoustic_meta" and result["ok"]:
            calls[2][1]["time_sec"] = result["data"]["whistle_time_sec"]
        rules = result["data"].get("rules", [])
    complete = success and bool(rules) and number is not None
    # Simulate temporal quantization within the supplied clip, never read ground truth labels.
    drift = min((end - start) * .3, (.65 if grounded else 1.) / fps)
    reason = f"离线模拟，依据提示暂判为{CALL_CATEGORY_LABELS[category]}。"
    if rules:
        reason += rules[0]["article_no"] + "：" + rules[0]["snippet"]
    if not complete:
        reason += "证据不足，需人工复核。"
    return dict(status="completed" if complete else "fallback", suggested_start_sec=round(start + drift, 6),
                suggested_end_sec=round(end - .8 * drift, 6), predicted_call=category,
                confidence=(.91 if grounded else .8) if complete else .42, cited_rules=rules,
                reasoning_zh=reason)


def _vlm(data, strategy, invoke, send):
    key = os.getenv("VLM_API_KEY", "").strip()
    if not key:
        raise ValueError("missing credentials")
    url = os.getenv("VLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    parts = urlsplit(url)
    if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password
            or parts.fragment or key in url):
        raise ValueError("invalid endpoint")
    if not parts.path.endswith("/chat/completions"):
        url = parts._replace(path=parts.path + "/chat/completions").geturl()
    prompt = ("结合工具返回的实拍视频帧与本轮检索的 FIBA 条款确定片段起止点并解释判罚依据。"
              "模拟帧不能作为实拍证据。仅引用本轮检索条款。"
              "最终输出 JSON，字段 suggested_start_sec, suggested_end_sec, predicted_call, "
              "confidence, cited_rule_ids, reasoning_zh。predicted_call 取值 " + ",".join(CALL_CATEGORY_LABELS))
    context = {k: data.get(k) for k in ("media_id", "event_id", "start_sec", "end_sec", "whistle_time_sec", "query_hint")}
    messages = [dict(role="system", content=prompt),
                dict(role="user", content=json.dumps(context | {"strategy": strategy}, ensure_ascii=False))]
    remaining = strategy["max_tool_steps"]
    retrieved = {}
    while True:
        body = dict(model=os.getenv("VLM_MODEL", "gpt-4o-mini"), messages=messages, tools=_SCHEMAS,
                    tool_choice="auto" if remaining else "none", temperature=0)
        request = Request(url, data=json.dumps(body).encode(),
                          headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        message = send(request, 60)["choices"][0]["message"]
        calls = message.get("tool_calls")
        if not calls:
            answer = json.loads(message["content"])
            break
        if len(calls) > remaining:
            raise ValueError("tool budget exceeded")
        messages.append(message)
        images = []
        names = []
        for call in calls:
            function = call["function"]
            name = function["name"]
            args = json.loads(function["arguments"])
            if (name not in _TOOLS or not isinstance(args, dict) or key in function["arguments"]
                    or _JPEG_DATA.search(json.dumps(args, ensure_ascii=False))):
                raise ValueError("invalid tool call")
            if args.get("event_id", context["event_id"]) != context["event_id"]:
                raise ValueError("unrelated event")
            if args.get("media_id", context["media_id"]) != context["media_id"]:
                raise ValueError("unrelated media")
            if name == "search_fiba_rules" and type(args.get("top_k", 3)) is int:
                args["top_k"] = min(args.get("top_k", 3), strategy["rag_top_k"])
            result = invoke(name, args, images)
            if result["data"].get("image_count"):
                names.append(name)
            remaining -= 1
            for hit in result["data"].get("rules", []):
                retrieved[hit["rule_id"]] = hit
            messages.append(dict(role="tool", tool_call_id=call["id"],
                                 content=json.dumps(result, ensure_ascii=False, allow_nan=False)))
        if images:
            content = [dict(type="text", text=f"工具 {', '.join(names)} 返回的实拍视频帧（共 {len(images)} 张）：")]
            content.extend(dict(type="image_url", image_url=dict(url=url, detail="low")) for url in images[:8])
            messages.append(dict(role="user", content=content))
    category = answer["predicted_call"]
    start = answer.get("suggested_start_sec", data["start_sec"])
    end = answer.get("suggested_end_sec", data["end_sec"])
    confidence = answer["confidence"]
    reason = answer["reasoning_zh"]
    if isinstance(reason, str):
        reason = _JPEG_DATA.sub("[实拍帧已省略]", reason)
    ids = answer.get("cited_rule_ids")
    if ids is None:
        ids = [r["rule_id"] if isinstance(r, dict) else r for r in answer.get("cited_rules", [])]
    if not (category in CALL_CATEGORY_LABELS and type(start) in (float, int) and type(end) in (float, int)
            and 0 <= start < end < math.inf and type(confidence) in (float, int) and 0 <= confidence <= 1
            and isinstance(reason, str) and reason.strip() and isinstance(ids, list)):
        raise ValueError("invalid prediction")
    rules = [retrieved[rid] for rid in dict.fromkeys(ids) if rid in retrieved][:strategy["rag_top_k"]]
    return dict(status="completed" if rules and len(rules) == len(ids) else "fallback",
                suggested_start_sec=start, suggested_end_sec=end,
                predicted_call=category, confidence=confidence, cited_rules=rules, reasoning_zh=reason)


class AgentRunner:
    def __init__(self, settings=None, rag=None, trace_store=None, http_send=None):
        self.settings = settings or Settings()
        self.rag = rag or FibaRuleRag()
        self.trace_store = trace_store or TraceStore(self.settings.data_dir / "agent_traces" / "traces.jsonl")
        self.http_send = http_send or _send

    def run(self, payload: dict, *, db=None) -> dict:
        data = _inputs(payload, db)
        strategy = dict(strategy_id="baseline_v1", prompt_version="v1_concise", sample_fps=1.,
                        max_tool_steps=4, rag_top_k=2) | (data.get("strategy") or {})
        mode = data.get("backend_mode", "mock")
        if (mode not in ("mock", "vlm") or type(strategy["max_tool_steps"]) is not int
                or strategy["max_tool_steps"] < 1 or type(strategy["rag_top_k"]) is not int
                or strategy["rag_top_k"] < 0 or type(strategy["sample_fps"]) not in (float, int)
                or not .1 <= strategy["sample_fps"] <= 10):
            raise ValueError("后端模式、工具预算、检索数量或采样率无效")
        steps = []
        started = time.monotonic()
        grounded = strategy["prompt_version"] == "v2_rule_grounded"

        def invoke(name, args, images=None):
            before = time.monotonic()
            if name == "get_whistle_acoustic_meta":
                extra = dict(db=db, fallback_whistle_sec=data["whistle_time_sec"])
            elif name == "search_fiba_rules":
                extra = dict(rag=self.rag)
            else:
                extra = dict(db=db, settings=self.settings)
            result = _TOOLS[name](**args, **extra)
            urls = result["data"].pop("image_data_urls", [])
            tokens = 0
            if urls and result["data"].get("source") == "ffmpeg":
                result["data"]["image_count"] = len(urls)
                result["summary"] += f"，{len(urls)} 张 JPEG，共 {result['data']['jpeg_bytes']} 字节"
                tokens = len(urls) * (85 if name == "sample_frames" else 170)
                if images is not None:
                    images.extend(urls)
            frames = len(result["data"].get("frames", []))
            rules = len(result["data"].get("rules", []))
            latency = 4 + frames + rules * 2 if mode == "mock" else round((time.monotonic() - before) * 1000)
            _step(steps, name, args, result["summary"], latency,
                  80 + frames * 6 + rules * 45 + tokens, result["error_code"])
            return result

        if mode == "mock":
            prediction = _mock(data, strategy, invoke)
            latency = sum(s["latency_ms"] for s in steps) + (8 if grounded else 4)
        else:
            try:
                prediction = _vlm(data, strategy, invoke, self.http_send)
                if any(step["status"] == "error" for step in steps):
                    prediction["status"] = "fallback"
            except Exception:
                # Transport exceptions can contain the entire Authorization header.
                error = "VLM_REQUEST_FAILED" if os.getenv("VLM_API_KEY", "").strip() else "VLM_KEY_MISSING"
                _step(steps, "sample_frames", {}, "模型调用失败，无法继续采样，回退至输入区间",
                      round((time.monotonic() - started) * 1000), 0, error)
                prediction = dict(status="fallback", suggested_start_sec=data["start_sec"],
                                  suggested_end_sec=data["end_sec"], predicted_call="other",
                                  confidence=0., cited_rules=[], reasoning_zh="模型不可用，请人工复核。")
            latency = round((time.monotonic() - started) * 1000)
        tokens = sum(s["estimated_tokens"] for s in steps) + (150 if grounded else 90)
        return self.trace_store.append(dict(
            trace_id="trc_" + uuid4().hex, clip_id=data.get("clip_id"), media_id=data["media_id"],
            event_id=data.get("event_id"), backend_mode=mode, strategy_id=strategy["strategy_id"],
            predicted_call_label=CALL_CATEGORY_LABELS[prediction["predicted_call"]],
            total_latency_ms=latency, estimated_tokens=tokens, steps=steps,
            created_at=datetime.now(timezone.utc).isoformat(), **prediction))


def run_agent_analysis(payload: dict, *, db=None, settings=None, http_send=None) -> dict:
    return AgentRunner(settings=settings, http_send=http_send).run(payload, db=db)
