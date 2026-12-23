"""Per-instance rotating JSON logs with credential-safe diagnostics."""

from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import re
from time import monotonic

from app.workers import BackgroundTaskRunner


_SENSITIVE_NAME = r"api[_-]?key|authorization|credential|password|passphrase|secret|token"
_NAMED_SECRET = re.compile(
    rf"""(?i)(["']?[\w-]*(?:{_SENSITIVE_NAME})[\w-]*["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^,\s;&}}]+)"""
)
_AUTH = re.compile(r"(?i)\b(Bearer|Basic)\s+[^\s,;\x22\x27]+")
_USERINFO = re.compile(r"(?<=://)[^/\s\x22\x27]+@")
_OPERATIONS = {
    "/matches/{match_id}/media/upload": "upload",
    "/media/{media_id}/analysis-runs": "analysis",
    "/media/{media_id}/targeted-whistle-search": "targeted_search",
    "/media/{media_id}/refine-boundaries": "refine_boundaries",
    "/clips": "clip",
    "/clips/batch": "batch_clip",
    "/clips/{clip_id}/recut": "recut",
    "/system/backup": "backup",
    "/system/backup-full": "backup_full",
}


def redact(message):
    secrets = {value for name, value in os.environ.items()
               if value and re.search(_SENSITIVE_NAME, name, re.IGNORECASE)}
    for secret in sorted(secrets, key=len, reverse=True):
        message = message.replace(secret, "[REDACTED]")
    message = _USERINFO.sub("[REDACTED]@", message)
    message = _AUTH.sub("[REDACTED]", message)
    return _NAMED_SECRET.sub(r"\1[REDACTED]", message)


class _JsonFormatter(logging.Formatter):
    def format(self, record):
        fields = {"timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
                  "level": record.levelname, "message": redact(record.getMessage())}
        if record.exc_info and record.exc_info[0]:
            fields["exception"] = record.exc_info[0].__name__
        return json.dumps(fields, ensure_ascii=False)


@contextmanager
def runtime_logging(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.Logger("referee.runtime", logging.INFO)
    handler = RotatingFileHandler(path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
    handler.setFormatter(_JsonFormatter())
    logger.addHandler(handler)
    try:
        yield logger
    finally:
        logger.removeHandler(handler)
        handler.close()


def read_log_tail(path, lines):
    if not path.is_file():
        return []
    result = []
    for candidate in (path, *(path.with_name(f"{path.name}.{index}") for index in range(1, 4))):
        try:
            with candidate.open(encoding="utf-8", errors="replace") as stream:
                tail = deque(stream, maxlen=lines - len(result))
        except FileNotFoundError:
            continue
        result[:0] = [_redact_line(line.rstrip("\r\n")) for line in tail]
        if len(result) >= lines:
            break
    return result


def _redact_line(line):
    try:
        record = json.loads(line)
    except ValueError:
        return redact(line)
    return json.dumps(_redact_value(record), ensure_ascii=False)


def _redact_value(value):
    if isinstance(value, dict):
        return {redact(key): "[REDACTED]" if re.search(_SENSITIVE_NAME, key, re.IGNORECASE)
                else _redact_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    return redact(value) if isinstance(value, str) else value


class LoggedTaskRunner(BackgroundTaskRunner):
    def __init__(self, logger):
        super().__init__()
        self.logger = logger

    def publish(self, task_id, event):
        super().publish(task_id, event)
        status = event.get("status")
        if status in ("completed", "failed"):
            level = logging.ERROR if status == "failed" else logging.INFO
            self.logger.log(level, "task=%s status=%s events=%s", task_id, status, event.get("events_count", 0))


def log_activity(app):
    async def wrapped(scope, receive, send):
        if scope["type"] != "http":
            await app(scope, receive, send)
            return
        logger = getattr(scope["app"].state, "runtime_logger", None)
        if logger is None:
            await app(scope, receive, send)
            return
        start = monotonic()
        status = None

        async def capture(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await app(scope, receive, capture)
        except Exception as error:
            route = getattr(scope.get("route"), "path", "(unmatched)")
            logger.error("unhandled_exception method=%s route=%s type=%s",
                         scope["method"], route, type(error).__name__)
            if redact(str(error)) != str(error):
                raise RuntimeError("Request failed; see the service log for the exception type") from None
            raise
        else:
            if scope["method"] in ("POST", "PATCH"):
                route = getattr(scope.get("route"), "path", "")
                operation = _OPERATIONS.get(route.removeprefix("/api"))
                if operation:
                    logger.info("operation=%s status=%s duration_ms=%d",
                                operation, status, int(1000 * (monotonic() - start)))

    return wrapped
