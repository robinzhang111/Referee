def sample_metrics(sample: dict, trace: dict, valid_rule_ids: set[str]) -> dict:
    start, end = trace["suggested_start_sec"], trace["suggested_end_sec"]
    gt_start, gt_end = sample["gt_start_sec"], sample["gt_end_sec"]
    intersection = max(0, min(end, gt_end) - max(start, gt_start))
    union = max(end, gt_end) - min(start, gt_start)
    rules = trace["cited_rules"]
    grounded = bool(rules) and all(rule.get("rule_id") in valid_rule_ids for rule in rules)
    return {
        "mae_start_sec": abs(start - gt_start),
        "mae_end_sec": abs(end - gt_end),
        "mean_iou": intersection / union if union > 0 else 0.0,
        # 单标签多类别的 micro-F1 等于命中率。
        "call_f1": float(trace["predicted_call"] == sample["gt_call"]),
        "rule_grounding_rate": float(grounded),
        "avg_latency_ms": trace["total_latency_ms"],
        "avg_tokens": trace["estimated_tokens"],
    }


def aggregate_metrics(scores: list[dict]) -> dict:
    if not scores:
        return dict.fromkeys(("mae_start_sec", "mae_end_sec", "mean_iou", "call_f1",
                              "rule_grounding_rate", "avg_latency_ms", "avg_tokens"), 0.0)
    return {key: sum(row[key] for row in scores) / len(scores) for key in scores[0]}
