"""Standard-library data contracts shared by detector plugins and callers."""

from dataclasses import InitVar, dataclass, field
from math import isfinite
from pathlib import Path
from typing import Callable, Literal

ProgressCallback = Callable[[float, str], None]
StartSource = Literal["ai_possession", "fallback", "manual"]
EndSource = Literal["ai_reporting", "vlm_reporting", "fallback", "manual"]


def _validate_number(value: float, name: str, minimum: float = 0.0,
                     maximum: float | None = None) -> None:
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not isfinite(value) or value < minimum
            or (maximum is not None and value > maximum)):
        raise ValueError(f"Invalid {name}: {value!r}")


@dataclass
class MediaContext:
    media_path: Path
    duration_sec: float
    fps: float | None = None
    has_audio: bool = True

    def __post_init__(self) -> None:
        self.media_path = Path(self.media_path)
        _validate_number(self.duration_sec, "duration_sec")
        if self.fps is not None:
            _validate_number(self.fps, "fps")
            if self.fps == 0:
                raise ValueError("fps must be positive")


@dataclass
class DetectorInfo:
    name: str
    version: str
    kind: Literal["whistle", "possession", "reporting_end"]
    description: str
    default_params: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.name or not self.version or self.kind not in ("whistle", "possession", "reporting_end"):
            raise ValueError("Detector name, version and kind are required")
        if not isinstance(self.default_params, dict):
            raise ValueError("default_params must be an object")


@dataclass
class WhistleCandidate:
    whistle_time_sec: float
    duration_sec: float
    confidence: float
    peak_freq_hz: float | None = None
    evidence: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        _validate_number(self.whistle_time_sec, "whistle_time_sec")
        _validate_number(self.duration_sec, "duration_sec")
        if self.duration_sec == 0:
            raise ValueError("Candidate duration_sec must be positive")
        _validate_number(self.confidence, "confidence", maximum=1.0)
        if self.peak_freq_hz is not None:
            _validate_number(self.peak_freq_hz, "peak_freq_hz")
        if not isinstance(self.evidence, dict):
            raise ValueError("evidence must be an object")


@dataclass
class PossessionSuggestion:
    suggested_start_sec: float | None
    start_source: StartSource
    confidence: float | None = None
    evidence: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Invalid AI times are retained here so the pipeline can record a fallback.
        if self.start_source not in ("ai_possession", "fallback", "manual"):
            raise ValueError("Invalid start_source")
        if self.confidence is not None:
            _validate_number(self.confidence, "confidence", maximum=1.0)
        if not isinstance(self.evidence, dict):
            raise ValueError("evidence must be an object")


@dataclass
class ReportingEndSuggestion:
    suggested_end_sec: float | None
    end_source: EndSource
    confidence: float | None = None
    evidence: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.end_source not in ("ai_reporting", "vlm_reporting", "fallback", "manual"):
            raise ValueError("Invalid end_source")
        if self.confidence is not None:
            _validate_number(self.confidence, "confidence", maximum=1.0)
        if not isinstance(self.evidence, dict):
            raise ValueError("evidence must be an object")


@dataclass
class PipelineEvent:
    whistle_time_sec: float
    confidence: float | None
    suggested_start_sec: float
    start_source: StartSource
    suggested_end_sec: float
    end_offset_sec: float
    evidence: dict = field(default_factory=dict)
    end_source: InitVar[EndSource] = "fallback"

    def __post_init__(self, end_source: EndSource) -> None:
        # Legacy persistence passes asdict(event) straight to the pre-migration ORM.
        # The new source stays available to callers that explicitly persist it.
        self.end_source = end_source
