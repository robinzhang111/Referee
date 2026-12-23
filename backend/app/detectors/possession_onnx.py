"""Optional RGB/NCHW detector with postprocessed xyxy_conf_cls pixel boxes.

Frames are stretched to the sidecar input size and scaled to [0, 1]. Raw YOLO
heads need an export with postprocessing.
"""

from collections import defaultdict
from contextlib import closing
import os
from pathlib import Path

from .base import PossessionStartDetector
from .ball_wasb_onnx import WasbBallDetector
from .onnx_audio import numpy_module
from .possession_team import TEAM_DEFAULTS, infer_team_possession_start
from .possession_video import VideoMotionStartDetector, iter_video_frames, video_window
from .schemas import DetectorInfo, PossessionSuggestion, _validate_number
from .team_classifier import assign_teams_to_tracks, extract_jersey_color
from .tracker_bytetrack import ByteTrackLite
from .whistle_onnx import (SIDECAR_FIELDS, checked_model_sha256, create_session,
                           read_model_sidecar)

PROJECT_ROOT = Path(__file__).resolve().parents[3]
TRACK_DEFAULTS = {
    "max_lookback_sec": 24.0, "min_lead_sec": 0.0, "sample_fps": 8.0,
    "min_control_frames": 3, "min_control_sec": 0.25, "max_missing_sec": 0.35,
    "contact_distance": 0.2, "association_distance": 0.5,
    "max_uncertain_ratio": 0.5,
}


def track_params(params):
    if params is not None and not isinstance(params, dict):
        raise ValueError("params must be an object")
    values = TRACK_DEFAULTS | (params or {})
    for name in TRACK_DEFAULTS.keys() - {"min_control_frames"}:
        _validate_number(values[name], name,
                         maximum=1.0 if name == "max_uncertain_ratio" else None)
    for name in ("max_lookback_sec", "sample_fps", "min_control_sec", "association_distance"):
        if values[name] == 0:
            raise ValueError(f"{name} must be positive")
    if type(values["min_control_frames"]) is not int or values["min_control_frames"] < 3:
        raise ValueError("min_control_frames must be an integer >= 3")
    return values


def infer_possession_start_from_tracks(frames_detections, whistle_time_sec, params=None):
    """Consume (time_sec, balls, players), each box an xyxy sequence in one coordinate space.

    Associate geometry rather than per-frame list indices. Only short no-ball
    gaps with the same nearby player can bridge a control chain. A contested
    or free ball ends it. shortcut: no team labels, passes start a new chain;
    upgrade with validated team identities before claiming full team possessions.
    """
    values = track_params(params)
    _validate_number(whistle_time_sec, "whistle_time_sec")
    np = numpy_module()
    lower = max(0.0, whistle_time_sec - values["max_lookback_sec"])
    latest = whistle_time_sec - values["min_lead_sec"]
    states, segments = [], []
    chain = None
    previous_time = -1.0
    gap_limit = max(1 / values["sample_fps"], values["max_missing_sec"])

    def boxes_array(boxes):
        array = np.asarray(boxes, dtype=np.float64)
        if array.size == 0:
            return np.empty((0, 4))
        if (array.ndim != 2 or array.shape[1] != 4 or not np.isfinite(array).all()
                or np.any(array[:, 2:] <= array[:, :2])):
            raise ValueError("Track boxes must be finite xyxy rectangles with positive area")
        return array

    def neighbors(box, players):
        center = (box[:2] + box[2:]) / 2
        centers = (players[:, :2] + players[:, 2:]) / 2
        scale = np.linalg.norm(box[2:] - box[:2])
        return np.flatnonzero(np.linalg.norm(centers - center, axis=1) /
                              scale <= values["association_distance"])

    def finish():
        if chain and (chain["frames"] >= values["min_control_frames"]
                      and chain["end"] - chain["start"] + 1e-9 >= values["min_control_sec"]):
            segments.append({key: chain[key] for key in ("start", "end", "frames")})

    for time_sec, balls, players in frames_detections:
        _validate_number(time_sec, "frame time_sec")
        if time_sec <= previous_time:
            raise ValueError("Frame times must be strictly increasing")
        previous_time = time_sec
        if not lower <= time_sec < whistle_time_sec:
            continue
        balls, players = boxes_array(balls), boxes_array(players)
        holder = None
        if len(balls) == 0:
            state = "no_ball"
        elif len(balls) > 1:
            state = "contested"
        else:
            center = (balls[0, :2] + balls[0, 2:]) / 2
            sizes = players[:, 2:] - players[:, :2]
            gap = np.maximum(np.maximum(players[:, :2] - center, center - players[:, 2:]), 0)
            near = np.flatnonzero(np.linalg.norm(gap / sizes, axis=1) <= values["contact_distance"])
            state = "contact" if len(near) == 1 else "contested" if len(near) > 1 else "free_ball"
            if len(near) == 1:
                holder = int(near[0])
        states.append({"time_sec": time_sec, "state": state, "player_idx": holder})
        linked = (chain is not None and time_sec - chain["end"] <= gap_limit + 1e-9)
        nearby = neighbors(chain["box"], players) if linked else []
        if state == "no_ball" and linked and len(nearby) == 1:
            if time_sec - chain["end"] <= values["max_missing_sec"] + 1e-9:
                chain["box"] = players[nearby[0]]
                continue
        if state == "contact":
            if not (linked and len(nearby) == 1 and nearby[0] == holder):
                finish()
                chain = {"start": time_sec, "frames": 0}
            chain.update(end=time_sec, box=players[holder], frames=chain["frames"] + 1)
        else:
            finish()
            chain = None
    finish()
    uncertain = sum(state["state"] != "contact" for state in states) / max(1, len(states))
    evidence = {"lookback_start_sec": lower, "frame_count": len(states), "states": states,
                "control_segments": segments, "uncertain_ratio": uncertain,
                "selected_rule": "unknown"}
    # The last observed control must still be valid: never resurrect an old segment
    # after a long loss or an unresolved contest near the whistle.
    last = segments[-1] if segments else None
    current_valid = (chain is not None and last is not None and chain["start"] == last["start"])
    recent = bool(states and last and
                  whistle_time_sec - last["end"] <= gap_limit + 1e-9)
    if (not current_valid or not recent or uncertain > values["max_uncertain_ratio"]
            or last["start"] > latest):
        evidence["reason"] = "insufficient_control_evidence"
        return PossessionSuggestion(None, "ai_possession", None, evidence)
    evidence["selected_rule"] = "sustained_control"
    confidence = min(0.95, 0.6 + 0.35 * (1 - uncertain))
    return PossessionSuggestion(last["start"], "ai_possession", confidence, evidence)


class OnnxPossessionStartDetector(PossessionStartDetector):
    info = DetectorInfo(
        "onnx_possession_start", "1.0.0", "possession",
        "ONNX team possession with tracked jersey colors and optional WASB ball recovery.",
        TRACK_DEFAULTS | {"model_path": "", "confidence_threshold": 0.35,
                          "intra_op_num_threads": 0, "wasb_model_path": "",
                          "require_wasb": False, "heatmap_threshold": .5,
                          "max_pass_gap_sec": TEAM_DEFAULTS["max_pass_gap_sec"],
                          "max_dead_gap_sec": TEAM_DEFAULTS["max_dead_gap_sec"]},
    )

    def __init__(self, *, ffmpeg_path="ffmpeg"):
        self.ffmpeg_path = ffmpeg_path

    def model_path(self, params=None):
        explicit = (params or {}).get("model_path")
        return (Path(explicit).expanduser() if explicit else
                Path(os.environ.get("REFEREE_MODELS_DIR") or PROJECT_ROOT / "models") /
                "possession_det.onnx")

    def detect(self, ctx, whistle_time_sec, params=None, on_progress=None, *, on_frame=None):
        values = self.info.default_params | track_params(params)
        start = video_window(ctx, whistle_time_sec, values)
        _validate_number(values["confidence_threshold"], "confidence_threshold", maximum=1.0)
        threads = values["intra_op_num_threads"]
        if type(threads) is not int or threads < 0:
            raise ValueError("intra_op_num_threads must be a nonnegative integer")
        path = self.model_path(values)
        if not path.is_file():
            raise RuntimeError(f"ONNX possession weights missing: {path.name}; set model_path or REFEREE_MODELS_DIR")
        meta = {"input_width": 640, "input_height": 640, "ball_class_ids": [32],
                "player_class_ids": [0], "referee_class_ids": [], "rim_class_ids": [],
                "output_format": "xyxy_conf_cls"}
        class_fields = ("ball_class_ids", "player_class_ids", "referee_class_ids", "rim_class_ids")
        legacy = False
        sidecar = path.with_suffix(".meta.json")
        try:
            loaded = read_model_sidecar(path)
            if loaded.keys() - meta.keys() - SIDECAR_FIELDS:
                raise ValueError("metadata must be an object with supported fields")
            if sidecar.exists():
                legacy = not any(name in loaded for name in class_fields[2:])
                meta.update({key: loaded[key] for key in meta.keys() & loaded.keys()})
            for name in ("input_width", "input_height"):
                if type(meta[name]) is not int or meta[name] < 1:
                    raise ValueError(f"{name} must be a positive integer")
            used_classes = set()
            for name in class_fields:
                if (not isinstance(meta[name], list) or (name in class_fields[:2] and not meta[name])
                        or any(type(i) is not int or i < 0 for i in meta[name])):
                    raise ValueError(f"{name} must contain nonnegative class IDs")
                if used_classes.intersection(meta[name]):
                    raise ValueError("ball, player, referee and rim classes must be disjoint")
                used_classes.update(meta[name])
            if meta["output_format"] != "xyxy_conf_cls":
                raise ValueError("Only postprocessed xyxy_conf_cls output is supported")
        except (RuntimeError, ValueError) as exc:
            raise RuntimeError(f"Invalid ONNX possession metadata {sidecar.name}: {exc}") from exc
        digest = checked_model_sha256(path, loaded.get("sha256", ""))
        try:
            session = create_session(path, threads)
        except RuntimeError as exc:
            if isinstance(exc.__cause__, ImportError):
                raise RuntimeError('Install ONNX dependencies: python -m pip install "./backend[onnx]"') from exc
            raise
        np = numpy_module()
        if len(session.get_inputs()) != 1 or len(session.get_outputs()) != 1:
            raise RuntimeError("Possession ONNX requires one image input and one xyxy_conf_cls output")
        input_node, output_node = session.get_inputs()[0], session.get_outputs()[0]
        shape = (1, 3, meta["input_height"], meta["input_width"])
        if (input_node.type != "tensor(float)" or len(input_node.shape) != 4
                or any(type(size) is int and size > 0 and size != actual
                       for size, actual in zip(input_node.shape, shape))):
            raise RuntimeError(f"Possession ONNX input must be float32 RGB/NCHW {shape}; check metadata")
        wasb = WasbBallDetector(values["wasb_model_path"], required=values["require_wasb"],
                                heatmap_threshold=values["heatmap_threshold"], threads=threads)
        use_wasb = wasb.load()
        tracker = ByteTrackLite()
        records, legacy_detections = [], []
        color_samples = defaultdict(list)
        track_ids = set()
        previous_gray = None
        scene_threshold = VideoMotionStartDetector.info.default_params["scene_cut_threshold"]
        wasb_count = 0
        if on_progress:
            on_progress(0.0, "Inferring ball/player control")
        frames = iter_video_frames(ctx.media_path, start, whistle_time_sec,
                                   values["sample_fps"], meta["input_width"],
                                   meta["input_height"], "rgb24", self.ffmpeg_path)
        with closing(frames):
            for time_sec, frame in frames:
                tensor = np.ascontiguousarray(frame.transpose(2, 0, 1)[None], dtype=np.float32) / 255
                try:
                    raw = np.asarray(session.run([output_node.name], {input_node.name: tensor})[0])
                except Exception as exc:
                    raise RuntimeError(f"ONNX possession inference failed for {path.name}: {exc}") from exc
                if raw.ndim == 3 and raw.shape[0] == 1:
                    raw = raw[0]
                if raw.ndim != 2 or raw.shape[1] != 6 or not np.isfinite(raw).all():
                    raise RuntimeError("Possession ONNX output must be finite [N,6] or [1,N,6] xyxy_conf_cls")
                if (np.any((raw[:, 4] < 0) | (raw[:, 4] > 1))
                        or np.any(raw[:, 5] < 0) or np.any(raw[:, 5] != np.floor(raw[:, 5]))):
                    raise RuntimeError("Invalid ONNX confidence or class IDs")
                selected = raw[raw[:, 4] >= values["confidence_threshold"]]
                player_rows = raw[(raw[:, 4] >= tracker.low_thresh) &
                                  np.isin(raw[:, 5], meta["player_class_ids"])]
                if any(np.any(rows[:, 2:4] <= rows[:, :2]) for rows in (selected, player_rows)):
                    raise RuntimeError("Invalid ONNX xyxy boxes: require positive area")
                balls = selected[np.isin(selected[:, 5], meta["ball_class_ids"]), :4].tolist()
                rims = selected[np.isin(selected[:, 5], meta["rim_class_ids"]), :4].tolist()
                gray = frame[::4, ::4] @ np.array([.299, .587, .114], dtype=np.float32)
                scene_cut = (previous_gray is not None and
                             float(np.abs(gray - previous_gray).mean() / 255) > scene_threshold)
                previous_gray = gray
                if scene_cut:
                    tracker.reset()
                if use_wasb:
                    recovered = wasb.detect(frame, infer=not balls, scene_cut=scene_cut)
                    if recovered is not None:
                        balls = [recovered]
                        wasb_count += 1
                players = []
                for box in tracker.update((row[:4], row[4], row[5]) for row in player_rows):
                    track_ids.add(box.track_id)
                    players.append({"xyxy": box.xyxy, "track_id": box.track_id})
                    color = extract_jersey_color(frame, box.xyxy)
                    if color is not None:
                        color_samples[box.track_id].append(color)
                records.append({"time_sec": time_sec, "balls": balls, "players": players,
                                "rims": rims, "scene_cut": scene_cut})
                if on_frame:
                    records[-1]["referees"] = selected[
                        np.isin(selected[:, 5], meta["referee_class_ids"]), :4].tolist()
                if legacy and not use_wasb:
                    old_players = selected[np.isin(selected[:, 5], meta["player_class_ids"]), :4].tolist()
                    legacy_detections.append((time_sec, balls, old_players))
                if on_progress:
                    on_progress(min(0.99, (time_sec - start) / max(1e-9, whistle_time_sec - start)),
                                "Inferring ball/player control")
        teams = assign_teams_to_tracks(color_samples)
        for record in records:
            for player in record["players"]:
                player["team"] = teams.get(player["track_id"], "unknown")
        suggestion = infer_team_possession_start(records, whistle_time_sec, values)
        if legacy_detections and len(track_ids) == 1 and not any(
                r["scene_cut"] or len(old[2]) > 1 for r, old in zip(records, legacy_detections)):
            # WO-007 single-player exports still provide individual control evidence.
            individual = infer_possession_start_from_tracks(legacy_detections, whistle_time_sec, values)
            if individual.suggested_start_sec is not None:
                individual.evidence.update(team_timeline=suggestion.evidence["team_timeline"],
                                           attacking_team=None, boundary_reason="legacy_single_player")
                suggestion = individual
        suggestion.evidence.update(model_name=self.info.name, model_version=self.info.version,
                                   model_path_name=path.name, model_sha256=digest,
                                   wasb_frames=wasb_count, **meta)
        if "model_name" in loaded:
            suggestion.evidence["exported_model_name"] = loaded["model_name"]
        for key in ("export_source", "class_names"):
            if key in loaded:
                suggestion.evidence[key] = loaded[key]
        if use_wasb:
            suggestion.evidence["wasb_model_sha256"] = wasb.model_sha256
        if on_frame:
            for record in records:
                on_frame(record)
        if on_progress:
            on_progress(1.0, "Ball/player control inference complete")
        return suggestion
