import json
from pathlib import Path
from threading import Lock


_lock = Lock()


def _summary(run):
    candidate = run["candidate_strategy"]
    metrics = run["candidate_metrics"]
    return dict(
        run_id=run["run_id"], run_name=run["run_name"], dataset_source=run["dataset_source"],
        sample_count=run["sample_count"], created_at=run["created_at"],
        baseline_strategy_id=run["baseline_strategy"]["strategy_id"],
        candidate_strategy_id=candidate and candidate["strategy_id"],
        decision=run["promotion"]["decision"], total_badcases=run["badcase_summary"]["total_badcases"],
        baseline_mean_iou=run["baseline_metrics"]["mean_iou"], candidate_mean_iou=metrics and metrics["mean_iou"],
        baseline_call_f1=run["baseline_metrics"]["call_f1"], candidate_call_f1=metrics and metrics["call_f1"],
    )


class RunStore:
    def __init__(self, path: Path):
        self.path = path

    def append(self, record: dict) -> dict:
        line = json.dumps(record, ensure_ascii=False, allow_nan=False)
        with _lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as stream:
                stream.write(line + "\n")
        return record

    def _records(self):
        with _lock:
            if not self.path.exists():
                return
            with self.path.open(encoding="utf-8") as stream:
                for line in stream:
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(record, dict) and record.get("run_id"):
                        yield record

    def list_runs(self, limit=50, offset=0):
        records = [_summary(run) for run in self._records()]
        records.sort(key=lambda row: row["created_at"], reverse=True)
        return records[offset:offset + limit], len(records)

    def get_run(self, run_id):
        return next((run for run in self._records() if run["run_id"] == run_id), None)
