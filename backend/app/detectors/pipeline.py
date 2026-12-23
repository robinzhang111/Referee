"""Combine whistle candidates with AI suggestions or explicit fallback windows."""

from math import isfinite

from .audio_windows import normalize_search_windows
from .base import PossessionStartDetector, ReportingEndDetector, WhistleDetector
from .schemas import (MediaContext, PipelineEvent, PossessionSuggestion,
                      ProgressCallback, _validate_number)


def _build_event(whistle_time_sec: float, duration_sec: float, pre_roll_sec: float,
                 post_roll_sec: float, suggestion: PossessionSuggestion | None,
                 confidence: float | None, evidence: dict,
                 *, allow_manual: bool = False) -> PipelineEvent:
    _validate_number(duration_sec, "duration_sec")
    _validate_number(whistle_time_sec, "whistle_time_sec", maximum=duration_sec)
    _validate_number(pre_roll_sec, "pre_roll_sec")
    _validate_number(post_roll_sec, "post_roll_sec")
    start = suggestion.suggested_start_sec if suggestion else None
    valid = (isinstance(start, (int, float)) and not isinstance(start, bool)
             and isfinite(start) and 0 <= start < whistle_time_sec)
    accepted_sources = ("ai_possession", "manual") if allow_manual else ("ai_possession",)
    if valid and suggestion.start_source in accepted_sources:
        source = suggestion.start_source
        evidence = evidence | {"possession_evidence": dict(suggestion.evidence),
                               "possession_confidence": suggestion.confidence}
    else:
        if suggestion is None:
            reason = "no_possession_detector"
        elif start is None:
            reason = "unknown"
        elif not valid:
            reason = "invalid_start"
        else:
            reason = "non_ai_suggestion"
        evidence = evidence | {
            "fallback_reason": reason,
            "pre_roll_sec": pre_roll_sec,
            "raw_possession_evidence": dict(suggestion.evidence) if suggestion else None,
            "raw_possession_start_sec": (repr(start) if isinstance(start, float)
                                          and not isfinite(start) else start),
            "raw_possession_start_source": suggestion.start_source if suggestion else None,
        }
        start = max(0.0, whistle_time_sec - pre_roll_sec)
        source = "fallback"
    return PipelineEvent(whistle_time_sec, confidence, start, source,
                         min(duration_sec, whistle_time_sec + post_roll_sec),
                         post_roll_sec, evidence)


def run_detection_pipeline(
    ctx: MediaContext, whistle_detector: WhistleDetector,
    possession_detector: PossessionStartDetector | None = None, *,
    pre_roll_sec: float = 12.0, post_roll_sec: float = 3.0,
    whistle_params: dict | None = None, possession_params: dict | None = None,
    on_progress: ProgressCallback | None = None,
    reporting_end_detector: ReportingEndDetector | None = None,
    reporting_end_params: dict | None = None, search_windows=None,
) -> list[PipelineEvent]:
    _validate_number(pre_roll_sec, "pre_roll_sec")
    _validate_number(post_roll_sec, "post_roll_sec")
    lookahead = None
    if reporting_end_detector is not None:
        if reporting_end_params is not None and not isinstance(reporting_end_params, dict):
            raise ValueError("reporting_end_params must be an object")
        end_options = reporting_end_detector.info.default_params | (reporting_end_params or {})
        lookahead = end_options.get("max_lookahead_sec")
        if lookahead is not None:
            _validate_number(lookahead, "max_lookahead_sec")

    def whistle_progress(progress: float, message: str) -> None:
        if on_progress:
            on_progress(0.7 * max(0.0, min(1.0, progress)), message)

    if on_progress:
        on_progress(0.0, "Detecting whistles")
    windows = normalize_search_windows(search_windows, ctx.duration_sec)
    if windows is not None:
        whistle_params = (whistle_params or {}) | {"search_windows": windows}
    candidates = whistle_detector.detect(ctx, whistle_params, whistle_progress) if windows != [] else []
    if windows is not None:
        candidates = [candidate for candidate in candidates if any(
            start <= candidate.whistle_time_sec < end for start, end in windows)]
    if on_progress:
        on_progress(0.7, "Building start suggestions")
    events = []
    for index, candidate in enumerate(candidates):
        _validate_number(candidate.whistle_time_sec, "whistle_time_sec",
                         maximum=ctx.duration_sec)
        suggestion = (possession_detector.detect(ctx, candidate.whistle_time_sec,
                                                possession_params)
                      if possession_detector else None)
        evidence = dict(candidate.evidence) | {
            "whistle_duration_sec": candidate.duration_sec,
            "peak_freq_hz": candidate.peak_freq_hz,
        }
        event = _build_event(candidate.whistle_time_sec, ctx.duration_sec, pre_roll_sec, post_roll_sec,
                             suggestion, candidate.confidence, evidence)
        if reporting_end_detector is not None:
            end = reporting_end_detector.detect(ctx, candidate.whistle_time_sec, reporting_end_params)
            limit = (min(ctx.duration_sec, candidate.whistle_time_sec + lookahead)
                     if lookahead is not None else ctx.duration_sec)
            time = end.suggested_end_sec
            valid = (isinstance(time, (int, float)) and not isinstance(time, bool)
                     and isfinite(time) and candidate.whistle_time_sec <= time <= limit
                     and (time > candidate.whistle_time_sec or end.end_source == "fallback")
                     and end.end_source != "manual")
            event.evidence.update(reporting_end_evidence=dict(end.evidence),
                                  reporting_end_confidence=end.confidence)
            if valid:
                event.suggested_end_sec = time
                event.end_offset_sec = time - candidate.whistle_time_sec
                event.end_source = end.end_source
            else:
                event.suggested_end_sec = min(event.suggested_end_sec, limit)
                event.end_offset_sec = event.suggested_end_sec - candidate.whistle_time_sec
                event.evidence["reporting_end_fallback_reason"] = "unknown" if time is None else "invalid_end"
        events.append(event)
        if on_progress:
            on_progress(0.7 + 0.3 * (index + 1) / len(candidates),
                        f"Built event {index + 1}/{len(candidates)}")
    if on_progress:
        on_progress(1.0, "Detection pipeline complete")
    return events


def build_manual_event(
    whistle_time_sec: float, duration_sec: float, pre_roll_sec: float = 12.0,
    post_roll_sec: float = 3.0,
    possession_suggestion: PossessionSuggestion | None = None,
) -> PipelineEvent:
    """Manual whistle marking does not imply that its fallback start is manual."""
    return _build_event(whistle_time_sec, duration_sec, pre_roll_sec, post_roll_sec,
                        possession_suggestion, None, {}, allow_manual=True)
