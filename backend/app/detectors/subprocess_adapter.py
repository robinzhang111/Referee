"""One UTF-8 JSON request on stdin, one JSON result list on stdout, no shell."""

import json
import subprocess
from collections.abc import Sequence

from .base import PossessionStartDetector, WhistleDetector
from .schemas import (DetectorInfo, MediaContext, PossessionSuggestion,
                      ProgressCallback, WhistleCandidate, _validate_number)


class SubprocessDetectorAdapter:
    kind: str | None = None

    def __init__(self, command: Sequence[str], *, info: DetectorInfo,
                 timeout_sec: float = 60.0) -> None:
        if isinstance(command, (str, bytes)) or not command:
            raise ValueError("command must be a non-empty argument sequence")
        if any(not isinstance(arg, str) or not arg for arg in command):
            raise ValueError("command arguments must be non-empty strings")
        _validate_number(timeout_sec, "timeout_sec")
        if timeout_sec == 0:
            raise ValueError("timeout_sec must be positive")
        if self.kind is not None and info.kind != self.kind:
            raise ValueError(f"Expected {self.kind} detector info")
        self.command = list(command)
        self._info = info
        self.timeout_sec = timeout_sec

    @property
    def info(self) -> DetectorInfo:
        return self._info

    def _request(self, ctx: MediaContext, params: dict | None,
                 on_progress: ProgressCallback | None,
                 **extra: float) -> list[dict]:
        if params is not None and not isinstance(params, dict):
            raise ValueError("params must be an object")
        request = {"media_path": str(ctx.media_path), "duration_sec": ctx.duration_sec,
                   "params": self.info.default_params | (params or {})} | extra
        payload = json.dumps(request, ensure_ascii=False, allow_nan=False) + "\n"
        if on_progress:
            on_progress(0.0, f"Running {self.info.name}")
        try:
            result = subprocess.run(
                self.command, input=payload, capture_output=True, text=True,
                encoding="utf-8", timeout=self.timeout_sec,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(
                f"Detector {self.info.name} timed out after {self.timeout_sec}s"
            ) from exc
        except OSError as exc:
            raise RuntimeError(f"Could not start detector {self.info.name}: {exc}") from exc
        if result.returncode:
            raise RuntimeError(f"Detector {self.info.name} exited with code "
                               f"{result.returncode}: {result.stderr.strip()[-4000:]}")
        try:
            items = json.loads(result.stdout)
        except (ValueError, UnicodeError) as exc:
            raise ValueError(f"Detector {self.info.name} returned invalid JSON") from exc
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise ValueError(f"Detector {self.info.name} must return a JSON list of objects")
        return items


class SubprocessWhistleDetector(SubprocessDetectorAdapter, WhistleDetector):
    kind = "whistle"

    def detect(self, ctx: MediaContext, params: dict | None = None,
               on_progress: ProgressCallback | None = None) -> list[WhistleCandidate]:
        items = self._request(ctx, params, on_progress)
        try:
            candidates = [WhistleCandidate(**item) for item in items]
            for candidate in candidates:
                _validate_number(candidate.whistle_time_sec, "whistle_time_sec",
                                 maximum=ctx.duration_sec)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid whistle response from {self.info.name}: {exc}") from exc
        if on_progress:
            on_progress(1.0, f"Completed {self.info.name}")
        return candidates


class SubprocessPossessionDetector(SubprocessDetectorAdapter, PossessionStartDetector):
    kind = "possession"

    def detect(self, ctx: MediaContext, whistle_time_sec: float,
               params: dict | None = None,
               on_progress: ProgressCallback | None = None) -> PossessionSuggestion:
        _validate_number(whistle_time_sec, "whistle_time_sec", maximum=ctx.duration_sec)
        items = self._request(ctx, params, on_progress, whistle_time_sec=whistle_time_sec)
        if len(items) != 1:
            raise ValueError("Possession response must contain exactly one suggestion")
        try:
            suggestion = PossessionSuggestion(**items[0])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid possession response from {self.info.name}: {exc}") from exc
        if on_progress:
            on_progress(1.0, f"Completed {self.info.name}")
        return suggestion
