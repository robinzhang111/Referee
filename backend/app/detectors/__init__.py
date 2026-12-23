"""Public detector plugin API; optional inference dependencies load on demand."""

from .base import PossessionStartDetector, ReportingEndDetector, WhistleDetector
from .ball_wasb_onnx import WasbBallDetector
from .debug_overlay import render_possession_overlay
from .pipeline import build_manual_event, run_detection_pipeline
from .possession_fallback import FallbackPossessionDetector, MockAIPossessionDetector
from .possession_onnx import (OnnxPossessionStartDetector,
                              infer_possession_start_from_tracks)
from .possession_video import VideoMotionStartDetector
from .possession_team import infer_team_possession_start
from .registry import DetectorRegistry, default_registry
from .reporting_end import (FallbackReportingEndDetector, OnnxReportingEndDetector,
                            VideoReportingEndDetector)
from .schemas import (DetectorInfo, EndSource, MediaContext, PipelineEvent,
                      PossessionSuggestion, ReportingEndSuggestion, WhistleCandidate)
from .subprocess_adapter import (SubprocessDetectorAdapter,
                                 SubprocessPossessionDetector,
                                 SubprocessWhistleDetector)
from .team_classifier import assign_teams_to_tracks, extract_jersey_color
from .tracker_bytetrack import ByteTrackLite, TrackedBox
from .vlm_boundary import VlmPossessionStartDetector, VlmReportingEndDetector, detect_boundaries_with_vlm
from .whistle_baseline import NarrowbandWhistleDetector
from .whistle_onnx import (CedTinyWhistleDetector, FrameMN10WhistleDetector,
                           OnnxModelSpec, OnnxWhistleDetector)

__all__ = [
    "MediaContext", "WhistleCandidate", "PossessionSuggestion", "PipelineEvent",
    "DetectorInfo", "WhistleDetector", "PossessionStartDetector", "DetectorRegistry",
    "default_registry", "NarrowbandWhistleDetector", "FallbackPossessionDetector",
    "MockAIPossessionDetector", "run_detection_pipeline", "build_manual_event",
    "SubprocessDetectorAdapter", "SubprocessWhistleDetector", "SubprocessPossessionDetector",
    "OnnxModelSpec", "OnnxWhistleDetector", "FrameMN10WhistleDetector", "CedTinyWhistleDetector",
    "VideoMotionStartDetector", "OnnxPossessionStartDetector", "infer_possession_start_from_tracks",
    "ByteTrackLite", "TrackedBox", "extract_jersey_color", "assign_teams_to_tracks",
    "WasbBallDetector", "infer_team_possession_start",
    "render_possession_overlay",
    "EndSource", "ReportingEndDetector", "ReportingEndSuggestion", "FallbackReportingEndDetector",
    "OnnxReportingEndDetector", "VideoReportingEndDetector", "VlmPossessionStartDetector",
    "VlmReportingEndDetector", "detect_boundaries_with_vlm",
]
