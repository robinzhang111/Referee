"""Honest fallback windows and an opt-in test double for a future AI plugin."""

from .base import PossessionStartDetector
from .schemas import (DetectorInfo, MediaContext, PossessionSuggestion,
                      ProgressCallback, _validate_number)


class FallbackPossessionDetector(PossessionStartDetector):
    info = DetectorInfo("fallback_window", "1.0.0", "possession",
                        "Fixed pre-roll window; no AI possession inference.",
                        {"pre_roll_sec": 12.0})

    def detect(self, ctx: MediaContext, whistle_time_sec: float,
               params: dict | None = None,
               on_progress: ProgressCallback | None = None) -> PossessionSuggestion:
        _validate_number(whistle_time_sec, "whistle_time_sec", maximum=ctx.duration_sec)
        pre_roll = (params or {}).get("pre_roll_sec", self.info.default_params["pre_roll_sec"])
        _validate_number(pre_roll, "pre_roll_sec")
        if on_progress:
            on_progress(1.0, "Fallback window ready")
        return PossessionSuggestion(
            max(0.0, whistle_time_sec - pre_roll), "fallback", None,
            {"fallback_reason": "fallback_detector", "pre_roll_sec": pre_roll},
        )


class MockAIPossessionDetector(PossessionStartDetector):
    """Test double only; deliberately excluded from the default registry."""

    info = DetectorInfo("mock_ai_possession", "1.0.0", "possession",
                        "Test-only fixed AI suggestion (None means unknown).",
                        {"suggested_start_sec": None, "confidence": 0.9})

    def __init__(self, suggested_start_sec: float | None = None) -> None:
        self.suggested_start_sec = suggested_start_sec

    def detect(self, ctx: MediaContext, whistle_time_sec: float,
               params: dict | None = None,
               on_progress: ProgressCallback | None = None) -> PossessionSuggestion:
        values = self.info.default_params | (params or {})
        start = (params or {}).get("suggested_start_sec", self.suggested_start_sec)
        if on_progress:
            on_progress(1.0, "Mock possession suggestion ready")
        return PossessionSuggestion(start, "ai_possession",
                                    values["confidence"] if start is not None else None,
                                    {"mock": True})
