"""Combine narrowband timing with AudioSet whistle evidence."""

from bisect import bisect_left, bisect_right
from dataclasses import replace

from .base import WhistleDetector
from .schemas import DetectorInfo, _validate_number
from .whistle_baseline import NarrowbandWhistleDetector
from .whistle_onnx import FrameMN10WhistleDetector


PHYSICAL_DEFAULTS = {"whistle_ratio_threshold": 0.45, "min_snr_db": 5.0, "min_duration_sec": 0.08}
HYBRID_SENSITIVITY = {
    "conservative": {"onset_threshold": 0.20, "offset_threshold": 0.10, "whistle_ratio_threshold": 0.55},
    "balanced": {"onset_threshold": 0.10, "offset_threshold": 0.05, "whistle_ratio_threshold": 0.45},
    "sensitive": {"onset_threshold": 0.08, "offset_threshold": 0.04, "whistle_ratio_threshold": 0.40},
}
FINETUNED_HYBRID_SENSITIVITY = {
    "conservative": {"onset_threshold": 0.60, "offset_threshold": 0.32, "whistle_ratio_threshold": 0.55,
                     "onnx_only_threshold": 0.72},
    "balanced": {"onset_threshold": 0.45, "offset_threshold": 0.22, "whistle_ratio_threshold": 0.45,
                 "onnx_only_threshold": 0.58},
    "sensitive": {"onset_threshold": 0.32, "offset_threshold": 0.16, "whistle_ratio_threshold": 0.40,
                  "onnx_only_threshold": 0.48},
}


class HybridWhistleDetector(WhistleDetector):
    def __init__(self):
        self.baseline = NarrowbandWhistleDetector()
        self.onnx = FrameMN10WhistleDetector()

    @property
    def info(self):
        defaults = self.onnx.info.default_params | self.baseline.info.default_params
        # An explicit min_rms disables the baseline's adaptive RMS floor.
        defaults.pop("min_rms")
        defaults.pop("target_class_indices")
        defaults.update(PHYSICAL_DEFAULTS, onset_threshold=0.10, offset_threshold=0.05, search_windows=None)
        return DetectorInfo("hybrid_whistle", "1.0.0", "whistle", "窄带物理 + ONNX AI 融合哨声检测", defaults)

    def sensitivity_params(self, level, params):
        presets = FINETUNED_HYBRID_SENSITIVITY if self.onnx.is_single_class(params) else HYBRID_SENSITIVITY
        return presets.get(level, {})

    def detect(self, ctx, params=None, on_progress=None):
        if params is not None and not isinstance(params, dict):
            raise ValueError("params must be an object")
        params = params or {}
        params = self.sensitivity_params("balanced", params) | params
        base_params = PHYSICAL_DEFAULTS | {key: params[key] for key in params if key in self.baseline.info.default_params}
        onnx_params = {key: params[key] for key in params if key in self.onnx.info.default_params}
        onnx_params["min_duration_sec"] = params.get("min_duration_sec", 0.06)
        if not self.onnx.model_path(onnx_params).is_file():
            return self.baseline.detect(ctx, base_params, on_progress)
        onnx_only = params.get("onnx_only_threshold", 0.28)
        _validate_number(onnx_only, "onnx_only_threshold", maximum=1.0)

        def progress(offset):
            return lambda fraction, message: on_progress(offset + fraction / 2, message)

        physical = self.baseline.detect(ctx, base_params, progress(0) if on_progress else None)
        # Keep the semantic detector's own cache namespace so standalone ONNX
        # and hybrid runs can share scores across threshold changes.
        semantic = self.onnx.detect(ctx, onnx_params, progress(.5) if on_progress else None)
        semantic = sorted(semantic, key=lambda hit: hit.whistle_time_sec)
        times = [hit.whistle_time_sec for hit in semantic]
        pairs = []
        for index, hit in enumerate(physical):
            start = bisect_left(times, hit.whistle_time_sec - .50)
            stop = bisect_right(times, hit.whistle_time_sec + .50)
            pairs.extend((abs(times[j] - hit.whistle_time_sec), index, j) for j in range(start, stop))
        used_physical, used_semantic = set(), set()
        fused = []
        for _, i, j in sorted(pairs):
            if i in used_physical or j in used_semantic:
                continue
            base, onnx = physical[i], semantic[j]
            fused.append(replace(base, confidence=min(.99, max(base.confidence, onnx.confidence + .35)),
                                 evidence=base.evidence | {"fusion": "both", "onnx": onnx.evidence,
                                                           "onnx_confidence": onnx.confidence}))
            used_physical.add(i)
            used_semantic.add(j)
        for hits, used, threshold, label in (
            (physical, used_physical, .88, "narrowband_strong"),
            (semantic, used_semantic, onnx_only, "onnx_only"),
        ):
            fused.extend(replace(hit, evidence=hit.evidence | {"fusion": label})
                         for i, hit in enumerate(hits) if i not in used and hit.confidence >= threshold)
        return sorted(fused, key=lambda hit: hit.whistle_time_sec)
