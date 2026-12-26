from collections.abc import Callable
from datetime import datetime, timezone
from uuid import uuid4

from app.schemas.agent_eval import EvalHarnessRunRequest

from .badcase import mine_badcases
from .dataset import load_benchmark_samples
from .metrics import aggregate_metrics, sample_metrics


def _promotion(samples, baseline, candidate, deltas, gate):
    if deltas is None:
        return dict(decision="BASELINE_ONLY", reason="仅运行基线策略", net_improved=False,
                    critical_regression_count=0, regressions=[])

    thresholds = {
        "mean_iou": gate.min_iou_delta,
        "call_f1": gate.min_call_f1_delta,
        "rule_grounding_rate": gate.min_rule_grounding_delta,
    }
    improved = (all(deltas[k] >= limit for k, limit in thresholds.items())
                and any(deltas[k] > 0 for k in thresholds))
    reasons = {
        "mean_iou": "时间区间 IoU 下降超过 0.05",
        "call_f1": "判罚由正确变为错误",
        "rule_grounding_rate": "新增规则幻觉或未命中",
    }
    regressions = []
    count = 0
    for sample, before, after in zip(samples, baseline, candidate, strict=True):
        if not sample["is_critical"]:
            continue
        failed = False
        for metric, reason in reasons.items():
            delta = round(after[metric] - before[metric], 12)
            if delta < (-0.05 if metric == "mean_iou" else 0):
                failed = True
                regressions.append(dict(sample_id=sample["sample_id"], is_critical=True,
                                        metric=metric, baseline_value=before[metric],
                                        candidate_value=after[metric], delta=delta, reason=reason))
        count += int(failed)

    if count > gate.max_critical_regressions:
        decision, reason = "REJECTED", f"{count} 条关键样本退化，超过容许值 {gate.max_critical_regressions}"
    elif not improved:
        decision, reason = "REJECTED", "核心指标未全部达到门槛或没有任何一项严格提升"
    else:
        decision, reason = "PROMOTED", f"核心指标净提升，关键退化样本数 {count} 在容许范围内"
    return dict(decision=decision, reason=reason, net_improved=improved,
                critical_regression_count=count, regressions=regressions)


def run_evaluation(request: EvalHarnessRunRequest | dict, *, db=None, settings=None,
                   analyze_fn: Callable[[dict], dict] | None = None,
                   valid_rule_ids: set[str] | None = None) -> dict:
    if isinstance(request, dict):
        request = EvalHarnessRunRequest.model_validate(request)
    config = request.model_dump()
    samples, source = load_benchmark_samples(
        request.dataset_source, db=db, custom_samples=config["custom_samples"],
    )
    if analyze_fn is None:
        from app.agent import run_agent_analysis

        def analyze_fn(payload):
            return run_agent_analysis(payload, db=db, settings=settings)

    if valid_rule_ids is None:
        from app.agent import FibaRuleRag

        valid_rule_ids = FibaRuleRag().all_rule_ids()

    def evaluate(strategy):
        traces, scores = [], []
        for sample in samples:
            payload = {key: sample[key] for key in (
                "clip_id", "media_id", "event_id", "whistle_time_sec", "query_hint"
            )}
            trace = analyze_fn(dict(payload, start_sec=sample["gt_start_sec"], end_sec=sample["gt_end_sec"],
                                    backend_mode=request.backend_mode, strategy=strategy))
            traces.append(trace)
            scores.append(sample_metrics(sample, trace, valid_rule_ids))
        return traces, scores, aggregate_metrics(scores)

    traces, baseline, metrics = evaluate(config["baseline_strategy"])
    summary, cases = mine_badcases(samples, traces, baseline)
    candidate = candidate_metrics = deltas = None
    if request.candidate_strategy is not None:
        _, candidate, candidate_metrics = evaluate(config["candidate_strategy"])
        deltas = {k: round(candidate_metrics[k] - v, 12) for k, v in metrics.items()}
    return dict(
        run_id="eval_" + uuid4().hex, run_name=request.run_name, dataset_source=source,
        sample_count=len(samples), backend_mode=request.backend_mode,
        baseline_strategy=config["baseline_strategy"], candidate_strategy=config["candidate_strategy"],
        baseline_metrics=metrics, candidate_metrics=candidate_metrics, metric_deltas=deltas,
        promotion=_promotion(samples, baseline, candidate, deltas, request.gate_config),
        badcase_summary=summary, badcases=cases, created_at=datetime.now(timezone.utc).isoformat(),
    )
