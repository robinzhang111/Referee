"""Low-resolution visual boundaries; continuous motion is deliberately unknown."""

from contextlib import closing
import subprocess
import tempfile

from .base import PossessionStartDetector
from .onnx_audio import numpy_module
from .schemas import (DetectorInfo, PossessionSuggestion, _validate_number)


def video_window(ctx, whistle_time_sec, values):
    _validate_number(whistle_time_sec, "whistle_time_sec", maximum=ctx.duration_sec)
    for name in ("max_lookback_sec", "min_lead_sec", "sample_fps"):
        _validate_number(values[name], name)
        if name != "min_lead_sec" and values[name] == 0:
            raise ValueError(f"{name} must be positive")
    return max(0.0, whistle_time_sec - values["max_lookback_sec"])


def iter_video_frames(media_path, start_sec, end_sec, sample_fps, width, height,
                      pixel_format="gray", ffmpeg_path="ffmpeg"):
    """Stream one resized frame at a time, with timestamps on the sampling grid."""
    np = numpy_module()
    if end_sec <= start_sec:
        return
    channels = 1 if pixel_format == "gray" else 3
    frame_bytes = width * height * channels
    command = [ffmpeg_path, "-hide_banner", "-loglevel", "error", "-nostdin",
               "-ss", str(start_sec), "-i", str(media_path),
               "-t", str(end_sec - start_sec), "-map", "0:v:0", "-an", "-sn", "-dn",
               "-vf", f"setpts=PTS-STARTPTS,fps={sample_fps}:start_time=0,scale={width}:{height}",
               "-pix_fmt", pixel_format, "-f", "rawvideo", "pipe:1"]
    with tempfile.TemporaryFile() as errors:
        try:
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            raise RuntimeError(f"Could not start ffmpeg: {exc}") from exc
        try:
            index = 0
            while data := process.stdout.read(frame_bytes):
                if len(data) != frame_bytes:
                    raise RuntimeError("ffmpeg returned an incomplete video frame")
                time_sec = start_sec + index / sample_fps
                if time_sec < end_sec:
                    shape = (height, width) if channels == 1 else (height, width, channels)
                    yield time_sec, np.frombuffer(data, dtype=np.uint8).reshape(shape)
                index += 1
            if process.wait():
                errors.seek(0)
                detail = errors.read()[-4000:].decode("utf-8", errors="replace")
                raise RuntimeError(f"ffmpeg video decode failed: {detail.strip()}")
        finally:
            process.stdout.close()
            if process.poll() is None:
                process.terminate()
            process.wait()


def _court_transitions(samples, step):
    """Require a settled side, sustained traversal of center, and opposite-side confirmation."""
    transitions = []
    side_start = None
    side = None
    for index, (time_sec, x) in enumerate(samples):
        if index and time_sec - samples[index - 1][0] > 2 * step + 1e-9:
            side = None
        zone = None if x is None else "left" if x < .35 else "right" if x > .65 else "center"
        if zone in ("left", "right"):
            if zone != side:
                side_start = index
        elif (zone == "center" and side in ("left", "right")
              and samples[index - 1][0] - samples[side_start][0] >= .5 - 1e-9):
            direction = 1 if side == "left" else -1
            onset_index = index - 1
            while (onset_index > side_start and
                   direction * (samples[onset_index][1] - samples[onset_index - 1][1]) >= .015):
                onset_index -= 1
            onset, initial_x = samples[onset_index]
            furthest = direction * x
            middle, opposite = 0, 0
            last_time = time_sec
            for arrival, position in samples[index:]:
                if (position is None or arrival - last_time > 2 * step + 1e-9
                        or arrival - onset > 5 or direction * position < furthest - .065):
                    break
                last_time = arrival
                furthest = max(furthest, direction * position)
                if .35 <= position <= .65:
                    middle += 1
                    opposite = 0
                elif (side == "left" and position > .65) or (side == "right" and position < .35):
                    opposite += 1
                    if middle >= 2 and opposite >= 2 and arrival - onset >= .75:
                        transitions.append({"start_sec": onset, "end_sec": arrival,
                                            "start_x_centroid": initial_x, "end_x_centroid": position})
                        break
                else:
                    break
        side = zone
    return transitions


class VideoMotionStartDetector(PossessionStartDetector):
    info = DetectorInfo(
        "video_motion_start", "1.0.0", "possession",
        "Visual scene cuts, fades, court transitions and calm-to-motion boundaries.",
        {"max_lookback_sec": 24.0, "min_lead_sec": 1.5, "sample_fps": 4.0,
         "frame_width": 160, "frame_height": 90, "scene_cut_threshold": 0.32,
         "calm_motion_threshold": 0.025, "calm_min_sec": 0.75,
         "resume_motion_threshold": 0.06},
    )

    def __init__(self, *, ffmpeg_path="ffmpeg"):
        self.ffmpeg_path = ffmpeg_path

    def detect(self, ctx, whistle_time_sec, params=None, on_progress=None):
        if params is not None and not isinstance(params, dict):
            raise ValueError("params must be an object")
        values = self.info.default_params | (params or {})
        start = video_window(ctx, whistle_time_sec, values)
        for name in ("frame_width", "frame_height"):
            if type(values[name]) is not int or values[name] < 1:
                raise ValueError(f"{name} must be a positive integer")
        for name in ("scene_cut_threshold", "calm_motion_threshold", "resume_motion_threshold"):
            _validate_number(values[name], name, maximum=1.0)
        if not (values["calm_motion_threshold"] < values["resume_motion_threshold"]
                < values["scene_cut_threshold"]):
            raise ValueError("Require calm_motion_threshold < resume_motion_threshold < scene_cut_threshold")
        _validate_number(values["calm_min_sec"], "calm_min_sec")
        if values["calm_min_sec"] == 0:
            raise ValueError("calm_min_sec must be positive")
        np = numpy_module()
        cuts, calm_segments, resumes = [], [], []
        fades, centers = [], []
        matte_start = None
        # Aggregate horizontal motion into left, center and right, preserving
        # each region's first moment so the centroid can move within a region.
        x_axis = (np.arange(values["frame_width"]) + .5) / values["frame_width"]
        zones = np.array_split(np.arange(values["frame_width"]), 3)
        previous = None
        calm_start = None
        count = 0
        latest = whistle_time_sec - values["min_lead_sec"]
        step = 1 / values["sample_fps"]
        if on_progress:
            on_progress(0.0, "Reading visual boundaries")
        frames = iter_video_frames(ctx.media_path, start, whistle_time_sec,
                                   values["sample_fps"], values["frame_width"],
                                   values["frame_height"], ffmpeg_path=self.ffmpeg_path)
        with closing(frames):
            for time_sec, frame in frames:
                count += 1
                brightness = float(frame.mean())
                spread = float(frame.std())
                matte = spread <= 3 or (spread <= 8 and (brightness <= 24 or brightness >= 231))
                if matte:
                    if matte_start is None:
                        matte_start = time_sec
                elif matte_start is not None:
                    if time_sec <= latest and .35 <= time_sec - matte_start <= 1.5:
                        fades.append({"start_sec": matte_start, "end_sec": time_sec})
                    matte_start = None
                if previous is not None:
                    difference = np.abs(np.subtract(frame, previous, dtype=np.int16))
                    motion = float(difference.mean() / 255)
                    centroid = None
                    if not matte and max(.004, values["calm_motion_threshold"] * .25) <= motion <= values["scene_cut_threshold"]:
                        columns = difference.sum(axis=0)
                        zone_energy = [columns[zone].sum() for zone in zones]
                        centroid = float(sum(columns[zone] @ x_axis[zone] for zone in zones) / sum(zone_energy))
                    # Allow one low-motion sample between observations, but
                    # never interpolate a centroid across a cut or matte.
                    if centroid is not None or matte or motion > values["scene_cut_threshold"]:
                        centers.append((time_sec, centroid))
                if previous is not None and time_sec <= latest:
                    if motion > values["scene_cut_threshold"]:
                        cuts.append(time_sec)
                        if calm_start is not None:
                            calm_segments.append([calm_start, time_sec - step])
                        calm_start = None
                    elif motion <= values["calm_motion_threshold"]:
                        if calm_start is None:
                            calm_start = time_sec - step
                    else:
                        if calm_start is not None:
                            calm_segments.append([calm_start, time_sec - step])
                            if (time_sec - step - calm_start + 1e-9 >= values["calm_min_sec"]
                                    and motion >= values["resume_motion_threshold"]):
                                resumes.append((time_sec, motion))
                        calm_start = None
                previous = frame
                if on_progress:
                    on_progress(min(0.99, (time_sec - start + step) /
                                    max(step, whistle_time_sec - start)), "Reading visual boundaries")
        if calm_start is not None:
            calm_segments.append([calm_start, min(latest, start + (count - 1) * step)])
        evidence = {"lookback_start_sec": start, "frame_count": count,
                    "scene_cuts": cuts, "calm_segments": calm_segments,
                    "fade_transitions": fades,
                    "selected_rule": "unknown"}
        court = [item for item in _court_transitions(centers, step) if item["start_sec"] <= latest]
        evidence["court_transitions"] = court
        boundaries = [(time, "scene_cut", .8) for time in cuts if not any(
            fade["start_sec"] <= time <= fade["end_sec"] for fade in fades)]
        boundaries.extend((fade["end_sec"], "fade_transition", .85) for fade in fades)
        boundary = max((time for time, _, _ in boundaries), default=start)
        choices = boundaries + [(item["start_sec"], "court_transition", .78) for item in court
                                if item["start_sec"] >= boundary]
        threshold = values["resume_motion_threshold"]
        for time_sec, motion in resumes:
            if time_sec >= boundary and not any(time_sec == fade["end_sec"] for fade in fades):
                choices.append((max(boundary, time_sec - .3), "calm_to_motion",
                                .55 + .4 * (motion - threshold) / (1 - threshold)))
        if choices:
            suggested, rule, confidence = max(choices, key=lambda item: item[0])
            evidence["selected_rule"] = rule
        else:
            suggested, confidence = None, None
            evidence["reason"] = "no_clear_visual_boundary"
        if on_progress:
            on_progress(1.0, "Visual boundary detection complete")
        return PossessionSuggestion(suggested, "ai_possession", confidence, evidence)
