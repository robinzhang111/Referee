"""Plugin interfaces; no database, API or media-engine imports."""

from abc import ABC, abstractmethod

from .schemas import (DetectorInfo, MediaContext, PossessionSuggestion,
                      ProgressCallback, ReportingEndSuggestion, WhistleCandidate)


class WhistleDetector(ABC):
    @property
    @abstractmethod
    def info(self) -> DetectorInfo:
        """Stable plugin identity and default parameters."""

    @abstractmethod
    def detect(self, ctx: MediaContext, params: dict | None = None,
               on_progress: ProgressCallback | None = None) -> list[WhistleCandidate]:
        """Return candidate whistle times relative to the beginning of the media."""


class PossessionStartDetector(ABC):
    @property
    @abstractmethod
    def info(self) -> DetectorInfo:
        """Stable plugin identity and default parameters."""

    @abstractmethod
    def detect(self, ctx: MediaContext, whistle_time_sec: float,
               params: dict | None = None,
               on_progress: ProgressCallback | None = None) -> PossessionSuggestion:
        """Return a start suggestion, or suggested_start_sec=None for unknown."""


class ReportingEndDetector(ABC):
    @property
    @abstractmethod
    def info(self) -> DetectorInfo:
        """Stable plugin identity and default parameters."""

    @abstractmethod
    def detect(self, ctx: MediaContext, whistle_time_sec: float,
               params: dict | None = None,
               on_progress: ProgressCallback | None = None) -> ReportingEndSuggestion:
        """Return a reporting end, or suggested_end_sec=None for unknown."""
