"""Local reporting-end heuristics and optional 17-keypoint ONNX pose inference."""

from contextlib import closing
import os
from pathlib import Path

from .base import ReportingEndDetector
from .onnx_audio import numpy_module
from .possession_video import iter_video_frames
from .schemas import DetectorInfo, ReportingEndSuggestion, _validate_number
from .whistle_onnx import checked_model_sha256, create_session, read_model_sidecar

PROJECT_ROOT = Path(__file__).resolve().parents[3]
WINDOW = {"max_lookahead_sec": 25., "min_post_sec": 2., "sample_fps": 3.,
          "table_zone": [.25, .65, .75, 1.]}


def _values(info, params):
    if params is not None and not isinstance(params, dict):
        raise ValueError("params must be an object")
    return info.default_params | (params or {})


def _window(ctx, whistle, values):
    _validate_number(whistle, "whistle_time_sec", maximum=ctx.duration_sec)
    for name in ("max_lookahead_sec", "min_post_sec", "sample_fps"):
        _validate_number(values[name], name)
    if values["sample_fps"] == 0 or values["max_lookahead_sec"] == 0:
        raise ValueError("sample_fps and max_lookahead_sec must be positive")
    zone = values["table_zone"]
    if not isinstance(zone, (list, tuple)) or len(zone) != 4:
        raise ValueError("table_zone must contain four normalized coordinates")
    for coord in zone:
        _validate_number(coord, "table_zone coordinate", maximum=1.)
    if not (zone[0] < zone[2] and zone[1] < zone[3]):
        raise ValueError("table_zone must have positive area")
    return min(ctx.duration_sec, whistle + values["max_lookahead_sec"])


def _result(time, rule, confidence, evidence, on_progress):
    if on_progress:
        on_progress(1., "Reporting end analysis complete")
    return ReportingEndSuggestion(time, "ai_reporting", confidence,
                                  evidence | {"selected_rule": rule})


class FallbackReportingEndDetector(ReportingEndDetector):
    info = DetectorInfo("fallback_end_window", "1.0.0", "reporting_end",
                        "Fixed post-whistle window.", {"post_roll_sec": 8.})

    def detect(self, ctx, whistle_time_sec, params=None, on_progress=None):
        post_roll = _values(self.info, params)["post_roll_sec"]
        _validate_number(whistle_time_sec, "whistle_time_sec", maximum=ctx.duration_sec)
        _validate_number(post_roll, "post_roll_sec")
        if on_progress:
            on_progress(1., "Fallback reporting end ready")
        return ReportingEndSuggestion(min(ctx.duration_sec, whistle_time_sec + post_roll),
                                      "fallback", evidence={"post_roll_sec": post_roll,
                                                            "selected_rule": "fallback_window"})


class VideoReportingEndDetector(ReportingEndDetector):
    info = DetectorInfo("video_reporting_end", "1.0.0", "reporting_end",
                        "Find reporting end from table motion, restart or a hard cut.",
                        WINDOW | {"frame_width": 160, "frame_height": 90, "table_active_threshold": .05,
                                  "calm_motion_threshold": .02, "resume_motion_threshold": .065,
                                  "scene_cut_threshold": .32, "min_activity_sec": .65, "min_calm_sec": .65})

    def __init__(self, *, ffmpeg_path="ffmpeg"):
        self.ffmpeg_path = ffmpeg_path

    def detect(self, ctx, whistle_time_sec, params=None, on_progress=None):
        values = _values(self.info, params)
        limit = _window(ctx, whistle_time_sec, values)
        width, height = values["frame_width"], values["frame_height"]
        if any(type(n) is not int or n < 2 for n in (width, height)):
            raise ValueError("Frame dimensions must be integers >= 2")
        for name in ("table_active_threshold", "calm_motion_threshold",
                     "resume_motion_threshold", "scene_cut_threshold"):
            _validate_number(values[name], name, maximum=1)
        calm = values["calm_motion_threshold"]
        if not calm < min(values["resume_motion_threshold"], values["table_active_threshold"]):
            raise ValueError("Motion thresholds must exceed calm_motion_threshold")
        for name in ("min_calm_sec", "min_activity_sec"):
            _validate_number(values[name], name)
        np = numpy_module()
        x1, y1, x2, y2 = values["table_zone"]
        zone = (slice(int(y1 * height), int(np.ceil(y2 * height))),
                slice(int(x1 * width), int(np.ceil(x2 * width))))
        outside_count = width * height - (zone[0].stop - zone[0].start) * (zone[1].stop - zone[1].start)
        step = 1 / values["sample_fps"]
        earliest = whistle_time_sec + values["min_post_sec"]
        previous = None
        active = quiet = calm_court = None
        reporting = False
        count = 0
        frames = iter_video_frames(ctx.media_path, whistle_time_sec, limit, values["sample_fps"],
                                   width, height, ffmpeg_path=self.ffmpeg_path)
        if on_progress:
            on_progress(0., "Scanning post-whistle video")
        with closing(frames):
            for time, frame in frames:
                count += 1
                evidence = {"lookahead_end_sec": limit, "table_zone": values["table_zone"], "frame_count": count}
                if previous is None:
                    previous = frame
                    continue
                diff = np.abs(np.subtract(frame, previous, dtype=np.int16))
                previous = frame
                motion = float(diff.mean() / 255)
                table = float(diff[zone].mean() / 255)
                court = float((diff.sum() - diff[zone].sum()) / (255 * outside_count)) if outside_count else motion
                if motion > values["scene_cut_threshold"]:
                    if time >= earliest:
                        return _result(time, "scene_cut", .8, evidence, on_progress)
                    active = quiet = calm_court = None
                    reporting = False
                    continue
                if table >= values["table_active_threshold"]:
                    active = time - step if active is None else active
                    reporting = reporting or time - active >= values["min_activity_sec"]
                    quiet = None
                else:
                    active = None
                    if reporting and table <= calm:
                        quiet = time - step if quiet is None else quiet
                        if time >= earliest and time - quiet >= values["min_calm_sec"]:
                            return _result(max(earliest, quiet), "table_activity_ended", .85, evidence, on_progress)
                    else:
                        quiet = None
                if motion <= calm:
                    calm_court = time - step if calm_court is None else calm_court
                else:
                    if (time >= earliest and calm_court is not None
                            and time - step - calm_court >= values["min_calm_sec"]
                            and court >= values["resume_motion_threshold"]):
                        return _result(time, "play_resumed", .75, evidence, on_progress)
                    calm_court = None
        return _result(None, "unknown", None, {"lookahead_end_sec": limit, "frame_count": count,
                                              "reason": "no_clear_reporting_boundary"}, on_progress)


class OnnxReportingEndDetector(ReportingEndDetector):
    info = DetectorInfo("onnx_reporting_end", "1.0.0", "reporting_end",
                        "Optional YOLO-Pose wrist, shoulder and table departure detection.",
                        WINDOW | {"model_path": "", "confidence_threshold": .35,
                                  "keypoint_threshold": .4, "min_gesture_sec": .65})

    def __init__(self, *, ffmpeg_path="ffmpeg"):
        self.ffmpeg_path = ffmpeg_path

    def detect(self, ctx, whistle_time_sec, params=None, on_progress=None):
        values = _values(self.info, params)
        limit = _window(ctx, whistle_time_sec, values)
        for name in ("confidence_threshold", "keypoint_threshold", "min_gesture_sec"):
            _validate_number(values[name], name, maximum=1 if name.endswith("threshold") else None)
        path = (Path(values["model_path"]).expanduser() if values["model_path"] else
                Path(os.environ.get("REFEREE_MODELS_DIR") or PROJECT_ROOT / "models") / "referee_pose.onnx")
        if not path.is_file():
            raise RuntimeError(f"ONNX reporting pose weights missing: {path.name}; set model_path or REFEREE_MODELS_DIR")
        meta = read_model_sidecar(path)
        width, height = meta.get("input_width", 640), meta.get("input_height", 640)
        if any(type(n) is not int or n < 1 for n in (width, height)):
            raise RuntimeError("Invalid ONNX reporting pose input dimensions")
        if meta.get("num_keypoints", 17) != 17:
            raise RuntimeError("ONNX reporting pose requires 17 keypoints")
        digest = checked_model_sha256(path, meta.get("sha256", ""))
        session = create_session(path)
        inputs, outputs = session.get_inputs(), session.get_outputs()
        shape = (1, 3, height, width)
        if (len(inputs) != 1 or len(outputs) != 1 or inputs[0].type != "tensor(float)"
                or len(inputs[0].shape) != 4
                or any(type(n) is int and n > 0 and n != size for n, size in zip(inputs[0].shape, shape))):
            raise RuntimeError("ONNX reporting pose requires one float32 RGB/NCHW input and one output")
        np = numpy_module()
        x1, y1, x2, y2 = values["table_zone"]
        table_center = np.array([(x1 + x2) / 2, (y1 + y2) / 2])
        step = 1 / values["sample_fps"]
        start, tracked, origin, last = None, None, None, None
        armed = False
        evidence = {"lookahead_end_sec": limit, "model_path_name": path.name, "model_sha256": digest}
        frames = iter_video_frames(ctx.media_path, whistle_time_sec, limit, values["sample_fps"],
                                   width, height, "rgb24", self.ffmpeg_path)
        if on_progress:
            on_progress(0., "Scanning post-whistle pose")
        with closing(frames):
            for time, frame in frames:
                tensor = np.ascontiguousarray(frame.transpose(2, 0, 1)[None], dtype=np.float32) / 255
                rows = np.asarray(session.run([outputs[0].name], {inputs[0].name: tensor})[0])
                if rows.ndim == 3 and rows.shape[0] == 1:
                    rows = rows[0]
                if rows.ndim == 2 and rows.shape[0] == 56 and rows.shape[1] not in (56, 57):
                    rows = rows.T
                if rows.ndim != 2 or rows.shape[1] not in (56, 57) or not np.isfinite(rows).all():
                    raise RuntimeError("Expected raw YOLO-Pose 56 channels or postprocessed 57-column rows")
                people = []
                for row in rows[rows[:, 4] >= values["confidence_threshold"]]:
                    post = len(row) == 57
                    center = (row[:2] + row[2:4]) / 2 if post else row[:2]
                    center = center / [width, height]
                    if np.any((center < 0) | (center > 1)):
                        continue
                    points = row[6 if post else 5:].reshape(17, 3)
                    arms = [(points[w, 1] < points[s, 1]) if
                            min(points[w, 2], points[s, 2]) >= values["keypoint_threshold"] else None
                            for s, w in ((5, 9), (6, 10))]
                    inside = x1 <= center[0] <= x2 and y1 <= center[1] <= y2
                    people.append((center, arms, inside))
                if last is not None and time - last > 2 * step + 1e-9:
                    start, tracked, origin, armed = None, None, None, False
                if tracked is None:
                    people = [person for person in people if person[2] and True in person[1]]
                if not people:
                    continue
                target = tracked if tracked is not None else table_center
                center, arms, inside = min(people, key=lambda p: np.linalg.norm(p[0] - target))
                if tracked is not None and np.linalg.norm(center - tracked) > .2:
                    continue
                tracked, last = center, time
                if not armed:
                    if inside and True in arms:
                        start = time if start is None else start
                        armed = time - start + 1e-9 >= values["min_gesture_sec"]
                        if armed:
                            origin = center
                    else:
                        start, tracked = None, None
                elif (time >= whistle_time_sec + values["min_post_sec"] and not inside
                      and arms == [False, False] and np.linalg.norm(center - table_center)
                      > np.linalg.norm(origin - table_center) + .05):
                    return _result(time, "pose_reporting_ended", .85, evidence, on_progress)
        return _result(None, "unknown", None, evidence | {"reason": "no_clear_pose_boundary"}, on_progress)
