import json
import os
import threading
from pathlib import Path

from app.config import Settings

_LOCK = threading.Lock()


def _redact(value, key):
    if isinstance(value, str):
        return value.replace(key, "[REDACTED]")
    if isinstance(value, list):
        return [_redact(item, key) for item in value]
    if isinstance(value, dict):
        return {name: _redact(item, key) for name, item in value.items()}
    return value


class TraceStore:
    def __init__(self, trace_path: Path | None = None):
        self.trace_path = trace_path or Settings().data_dir / "agent_traces" / "traces.jsonl"

    def append(self, record: dict) -> dict:
        key = os.getenv("VLM_API_KEY", "").strip()
        if key:
            record = _redact(record, key)
        line = json.dumps(record, ensure_ascii=False, allow_nan=False)
        with _LOCK:
            self.trace_path.parent.mkdir(parents=True, exist_ok=True)
            with self.trace_path.open("ab+") as stream:
                if stream.tell():
                    stream.seek(-1, 2)
                    if stream.read(1) != b"\n":
                        stream.write(b"\n")
                stream.write(line.encode("utf-8") + b"\n")
        return json.loads(line)

    def _records(self):
        with _LOCK:
            if not self.trace_path.exists():
                return
            with self.trace_path.open("rb") as stream:
                for line in stream:
                    try:
                        row = json.loads(line)
                    except (ValueError, UnicodeError):
                        continue
                    if isinstance(row, dict) and row.get("trace_id"):
                        yield row

    def list_traces(self, limit: int = 50, offset: int = 0, clip_id: str | None = None,
                    strategy_id: str | None = None, status: str | None = None) -> tuple[list[dict], int]:
        filters = dict(clip_id=clip_id, strategy_id=strategy_id, status=status)
        rows = [r for r in self._records()
                if all(value is None or r.get(k) == value for k, value in filters.items())]
        rows.sort(key=lambda r: str(r.get("created_at", "")), reverse=True)
        return rows[offset:offset + limit], len(rows)

    def get_trace(self, trace_id: str) -> dict | None:
        return next((r for r in self._records() if r["trace_id"] == trace_id), None)
