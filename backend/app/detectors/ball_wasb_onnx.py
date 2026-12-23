"""Optional three-frame WASB heatmap adapter. The last plane is the current frame."""

from collections import deque
import os
from pathlib import Path

from .onnx_audio import numpy_module
from .schemas import _validate_number
from .whistle_onnx import (SIDECAR_FIELDS, checked_model_sha256, create_session,
                           read_model_sidecar)

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class WasbBallDetector:
    def __init__(self, model_path=None, *, required=False, heatmap_threshold=0.5, threads=0):
        self.path = (Path(model_path).expanduser() if model_path else
                     Path(os.environ.get("REFEREE_MODELS_DIR") or PROJECT_ROOT / "models") / "wasb_ball.onnx")
        self.required = required
        self.threshold = heatmap_threshold
        self.threads = threads
        self.session = None
        self.frames = deque(maxlen=3)

    def load(self):
        if not self.path.is_file():
            if self.required:
                raise RuntimeError(f"WASB weights missing: {self.path.name}")
            return False
        sidecar = self.path.with_suffix(".meta.json")
        try:
            meta = read_model_sidecar(self.path)
            if meta.keys() - SIDECAR_FIELDS - {
                    "input_width", "input_height", "num_frames", "heatmap_threshold", "ball_radius_px"}:
                raise ValueError("unsupported metadata fields")
            if type(meta.get("num_frames", 3)) is not int or meta.get("num_frames", 3) != 3:
                raise ValueError("num_frames must be 3")
            self.width = meta.get("input_width", 640)
            self.height = meta.get("input_height", 360)
            self.threshold = meta.get("heatmap_threshold", self.threshold)
            self.radius = meta.get("ball_radius_px", 2.0)
            if any(type(n) is not int or n <= 0 for n in (self.width, self.height)):
                raise ValueError("input dimensions must be positive integers")
            _validate_number(self.threshold, "heatmap_threshold", maximum=1.0)
            _validate_number(self.radius, "ball_radius_px")
            if self.radius == 0:
                raise ValueError("ball_radius_px must be positive")
        except (RuntimeError, ValueError) as exc:
            raise RuntimeError(f"Invalid WASB metadata {sidecar.name}: {exc}") from exc
        self.model_sha256 = checked_model_sha256(self.path, meta.get("sha256", ""))
        self.metadata = meta
        session = create_session(self.path, self.threads)
        inputs, outputs = session.get_inputs(), session.get_outputs()
        expected = (1, 9, self.height, self.width)
        if (len(inputs) != 1 or len(outputs) != 1 or inputs[0].type != "tensor(float)"
                or len(inputs[0].shape) != 4
                or any(type(n) is int and n != size for n, size in zip(inputs[0].shape, expected))):
            raise RuntimeError(f"WASB requires float32 input {expected} and one heatmap output")
        self.input_name, self.output_name = inputs[0].name, outputs[0].name
        self.session = session
        return True

    def detect(self, frame_rgb, *, infer=True, scene_cut=False):
        if self.session is None and not self.load():
            return None
        np = numpy_module()
        if scene_cut:
            self.frames.clear()
        height, width = frame_rgb.shape[:2]
        rows = np.arange(self.height) * height // self.height
        cols = np.arange(self.width) * width // self.width
        self.frames.append(frame_rgb[rows[:, None], cols].transpose(2, 0, 1))
        if not infer or len(self.frames) < 3:
            return None
        tensor = np.concatenate(self.frames)[None].astype(np.float32) / 255
        try:
            raw = np.asarray(self.session.run([self.output_name], {self.input_name: tensor})[0])
        except Exception as exc:
            raise RuntimeError(f"WASB inference failed for {self.path.name}: {exc}") from exc
        if (raw.ndim != 4 or raw.shape[:2] != (1, 3) or not raw.size
                or not np.isfinite(raw).all() or np.any((raw < 0) | (raw > 1))):
            raise RuntimeError("WASB output must be a [1,3,H,W] probability heatmap")
        heat = raw[0, -1]
        row, col = np.unravel_index(heat.argmax(), heat.shape)
        if heat[row, col] < self.threshold:
            return None
        x = (col + .5) * width / heat.shape[1]
        y = (row + .5) * height / heat.shape[0]
        r = self.radius
        return [max(0., x - r), max(0., y - r), min(width, x + r), min(height, y + r)]
