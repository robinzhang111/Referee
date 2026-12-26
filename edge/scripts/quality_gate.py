"""模型与端侧引擎准入检查。支持单工作点、阈值扫描和量化评测报告。"""
import argparse
from decimal import Decimal
import json
import math
from pathlib import Path
import sys

DEFAULTS = {
    "min_recall": 0.75,
    "max_fa_per_hour": 15.0,
    "max_golden_abs_err": 1e-4,
    "max_int8_recall_drop": 0.05,
}
MISSING = object()


def read_object(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} 顶层应为 JSON 对象")
    return data


def number(value, name, *, ratio=False):
    if (type(value) not in (int, float) or not math.isfinite(value)
            or value < 0 or (ratio and value > 1)):
        raise ValueError(f"{name} 应为{' [0, 1] 内的' if ratio else '非负'}有限数值")
    return value


def synthetic():
    import numpy as np

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from edge.python_eval.eval_harness import sweep_thresholds
    from edge.python_eval.mel_frontend import compute_log_mel

    times = np.arange(250) * .04
    probs = np.zeros_like(times)
    for start in (25, 100, 175):
        probs[start:start + 5] = [.6, .8, .95, .8, .6]

    def score(values):
        return sweep_thresholds(times, values, [1, 4, 7], 10, thresholds=[.5])["best_f1"]

    # 这里只模拟帧概率量化，真实模型使用量化评测报告。
    fp32 = score(probs.astype(np.float32))
    int8 = score(np.rint(probs * 127).astype(np.int8) / 127.)

    # 冻结单位脉冲在中心帧的五个 Mel 频带，避免用同一实现现场生成参考值。
    pcm = np.zeros(1600, dtype=np.float32)
    pcm[800] = 1
    actual = compute_log_mel(pcm)[[0, 32, 64, 96, 127], 5]
    golden = np.array([-2.3236191, .3051392, .7615863, 1.1728313, 1.4592584])
    return dict(int8, fp32_recall=fp32["recall"],
                golden_max_abs_err=float(np.max(np.abs(actual - golden))))


def points(report):
    if "matches" in report:
        for match, track in report["matches"].items():
            for snr, models in track["levels"].items():
                yield f"{match}/{snr}", models["INT8"]["best_f1"], models["FP32"]["best_f1"]["recall"]
    elif "models" in report:
        rows = report["models"]
        yield "INT8", rows["INT8 Pure-Mel ONNX"], rows[report["reference"]]["recall"]
    else:
        for name, row in report.get("results", {"default": report}).items():
            point = row.get("best_f1", row)
            yield name, point, point.get("fp32_recall", report.get("fp32_recall", MISSING))


def evaluate(report, limits, golden):
    checks = []

    def check(source, rule, value, reason):
        limit = limits[rule]
        failed = value < limit if rule == "min_recall" else value > limit
        checks.append(dict(source=source, rule=rule, actual=value, threshold=limit,
                           reason=reason if failed else "达标", passed=not failed))

    for name, point, fp32 in points(report):
        recall = number(point["recall"], "recall", ratio=True)
        fa = number(point["fa_per_hour"], "fa_per_hour")
        check(name, "min_recall", recall, "召回率低于下限")
        check(name, "max_fa_per_hour", fa, "每小时误报数超过上限")
        drop = point.get("int8_recall_drop", report.get("int8_recall_drop", MISSING))
        if drop is not MISSING:
            drop = number(drop, "int8_recall_drop", ratio=True)
        if fp32 is not MISSING or "int8_recall" in point:
            base = number(fp32, "fp32_recall", ratio=True)
            quant = number(point.get("int8_recall", recall), "int8_recall", ratio=True)
            # 按十进制相减，避免 0.8 - 0.75 在边界被误拦截。
            delta = float(Decimal(str(base)) - Decimal(str(quant)))
            drop = max(0, delta, 0 if drop is MISSING else drop)
        if drop is not MISSING:
            check(name, "max_int8_recall_drop", drop, "INT8 召回率下降超过上限")
    if not checks:
        raise ValueError("评测报告缺少工作点")
    if golden is None:
        golden = report.get("golden_max_abs_err", report.get("golden_max_err", MISSING))
    if golden is not MISSING:
        check("Golden", "max_golden_abs_err", number(golden, "golden_max_abs_err"),
              "Golden 最大绝对误差超过上限")
    return checks


def markdown(result):
    lines = [f"# Quality Gate · {result['status']}", "", result["mode"], "",
             "|工作点|规则|实测值|阈值|判定|", "|---|---|---:|---:|---|"]
    for item in result["checks"]:
        lines.append("|{source}|{rule}|{actual}|{threshold}|{reason}|".format(**item))
    if "error" in result:
        lines.append(f"\n拦截原因：{result['error']}")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--eval-json", type=Path, help="评测 JSON，单点包含 recall、fa_per_hour")
    source.add_argument("--self-check-synthetic", action="store_true", help="运行合成事件与 Mel Golden 自检")
    parser.add_argument("--thresholds-json", type=Path, help=f"局部覆盖默认阈值 {DEFAULTS}")
    parser.add_argument("--golden-max-err", type=float, help="Golden 实测最大绝对误差")
    parser.add_argument("--output-json", type=Path)
    parser.add_argument("--output-md", type=Path)
    args = parser.parse_args()
    result = dict(status="BLOCKED", mode="合成自检" if args.self_check_synthetic else "评测报告",
                  checks=[], failures=[])
    try:
        limits = DEFAULTS.copy()
        if args.thresholds_json:
            for key, value in read_object(args.thresholds_json).items():
                if key not in limits:
                    raise ValueError(f"未知阈值 {key}")
                limits[key] = number(value, key, ratio="recall" in key)
        report = synthetic() if args.self_check_synthetic else read_object(args.eval_json)
        result["checks"] = evaluate(report, limits, args.golden_max_err)
        result["failures"] = [item for item in result["checks"] if not item["passed"]]
        if not result["failures"]:
            result["status"] = "PASSED"
    except (ValueError, OSError, KeyError, TypeError, AttributeError, OverflowError) as exc:
        result["error"] = f"输入无效或缺少指标：{exc}"

    payload = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
    print(payload)
    for path, content in ((args.output_json, payload + "\n"), (args.output_md, markdown(result))):
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    return int(result["status"] == "BLOCKED")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
