from collections import defaultdict


ADVICE = {
    "tool_timeout_or_error": ("工具超时或报错", "检查失败工具的参数与超时设置"),
    "rule_hallucination": ("规则幻觉或未命中", "增加规则检索条数并校验引用编号"),
    "call_misclassification": ("判罚类别预测错误", "复核接触位置与判罚要件"),
    "boundary_drift_start": ("起点边界漂移", "提升采样帧率并回看进攻起点"),
    "boundary_drift_end": ("终点边界漂移", "提高哨后采样密度并复核结束时间"),
    "low_confidence_fallback": ("低置信度兜底", "放宽工具步数限制并转人工复核"),
}


def mine_badcases(samples, traces, scores):
    cases = []
    groups = defaultdict(list)
    for sample, trace, score in zip(samples, traces, scores, strict=True):
        flags = {
            "tool_timeout_or_error": any(step["status"] in ("error", "failed") for step in trace["steps"]),
            "rule_hallucination": not score["rule_grounding_rate"],
            "call_misclassification": not score["call_f1"],
            "boundary_drift_start": score["mae_start_sec"] > 1.5,
            "boundary_drift_end": score["mae_end_sec"] > 1.5,
            "low_confidence_fallback": trace["confidence"] < 0.55 or trace["status"] == "fallback",
        }
        modes = [mode for mode, hit in flags.items() if hit]
        if not modes:
            continue
        for mode in modes:
            groups[mode].append(sample["sample_id"])
        label, advice = ADVICE[modes[0]]
        cases.append(dict(
            sample_id=sample["sample_id"], clip_id=sample["clip_id"], trace_id=trace["trace_id"],
            strategy_id=trace["strategy_id"], failure_modes=modes, primary_mode=modes[0],
            gt_start_sec=sample["gt_start_sec"], pred_start_sec=trace["suggested_start_sec"],
            gt_end_sec=sample["gt_end_sec"], pred_end_sec=trace["suggested_end_sec"],
            iou=score["mean_iou"], gt_call=sample["gt_call"], pred_call=trace["predicted_call"],
            confidence=trace["confidence"], summary=f"{label}，建议{advice}",
        ))
    stats = [
        dict(mode=mode, label=ADVICE[mode][0], count=len(ids), ratio=len(ids) / len(cases), sample_ids=ids)
        for mode, ids in sorted(groups.items(), key=lambda item: -len(item[1]))
    ]
    return dict(total_badcases=len(cases), badcase_rate=len(cases) / len(samples) if samples else 0,
                failure_modes=stats), cases
