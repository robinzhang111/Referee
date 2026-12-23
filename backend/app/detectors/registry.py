"""Explicit registration without discovery side effects or model imports."""

from .base import PossessionStartDetector, ReportingEndDetector, WhistleDetector
from .possession_fallback import FallbackPossessionDetector
from .possession_onnx import OnnxPossessionStartDetector
from .possession_video import VideoMotionStartDetector
from .reporting_end import (FallbackReportingEndDetector, OnnxReportingEndDetector,
                            VideoReportingEndDetector)
from .schemas import DetectorInfo
from .vlm_boundary import VlmPossessionStartDetector, VlmReportingEndDetector
from .whistle_baseline import NarrowbandWhistleDetector
from .whistle_hybrid import HybridWhistleDetector
from .whistle_onnx import CedTinyWhistleDetector, FrameMN10WhistleDetector


Detector = WhistleDetector | PossessionStartDetector | ReportingEndDetector


class DetectorRegistry:
    def __init__(self) -> None:
        self._detectors: dict[str, Detector] = {}
        self._on_demand: set[str] = set()

    def register(self, detector: Detector, *, on_demand=False) -> None:
        if not isinstance(detector, Detector):
            raise TypeError("Detector must implement a detector ABC")
        expected = ("whistle" if isinstance(detector, WhistleDetector) else
                    "possession" if isinstance(detector, PossessionStartDetector) else "reporting_end")
        if detector.info.kind != expected:
            raise ValueError("Detector info.kind does not match its interface")
        if detector.info.name in self._detectors:
            raise ValueError(f"Detector already registered: {detector.info.name}")
        self._detectors[detector.info.name] = detector
        if on_demand:
            self._on_demand.add(detector.info.name)

    def get(self, name: str, kind: str | None = None) -> Detector:
        detector = self._detectors[name]
        if kind is not None and detector.info.kind != kind:
            raise KeyError(f"No {kind} detector named {name}")
        return detector

    def list(self, kind: str | None = None, *, include_on_demand=False) -> list[DetectorInfo]:
        """List a category; optional plugins remain available through get()."""
        if kind not in (None, "whistle", "possession", "reporting_end"):
            raise ValueError(f"Invalid detector kind: {kind}")
        return [detector.info for name, detector in sorted(self._detectors.items())
                if kind is None or (detector.info.kind == kind
                                    and (include_on_demand or name not in self._on_demand))]


default_registry = DetectorRegistry()
default_registry.register(NarrowbandWhistleDetector())
default_registry.register(HybridWhistleDetector())
default_registry.register(FallbackPossessionDetector())
default_registry.register(FrameMN10WhistleDetector())
default_registry.register(CedTinyWhistleDetector())
default_registry.register(VideoMotionStartDetector())
default_registry.register(OnnxPossessionStartDetector())
default_registry.register(FallbackReportingEndDetector())
default_registry.register(VideoReportingEndDetector())
default_registry.register(OnnxReportingEndDetector())
default_registry.register(VlmPossessionStartDetector(), on_demand=True)
default_registry.register(VlmReportingEndDetector())
