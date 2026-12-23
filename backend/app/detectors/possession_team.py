"""Infer a team possession from stable contacts and explicit play boundaries."""

from .onnx_audio import numpy_module
from .schemas import PossessionSuggestion, _validate_number

TEAM_DEFAULTS = {
    "max_lookback_sec": 24., "min_lead_sec": 0., "sample_fps": 8.,
    "min_control_frames": 3, "min_control_sec": .25, "contact_distance": .2,
    "max_pass_gap_sec": 2., "max_dead_gap_sec": 3., "max_uncertain_ratio": .5,
}
TEAMS = ("team_a", "team_b")


def infer_team_possession_start(frame_records, whistle_time_sec, params=None):
    """Records use xyxy balls/rims and player dicts with xyxy, track_id and team."""
    values = TEAM_DEFAULTS | (params or {})
    _validate_number(whistle_time_sec, "whistle_time_sec")
    for name in TEAM_DEFAULTS.keys() - {"min_control_frames"}:
        _validate_number(values[name], name, maximum=1 if name == "max_uncertain_ratio" else None)
    if not values["sample_fps"] or type(values["min_control_frames"]) is not int or values["min_control_frames"] < 1:
        raise ValueError("Positive sample_fps and min_control_frames are required")
    np = numpy_module()
    lower = max(0., whistle_time_sec - values["max_lookback_sec"])
    step = 1 / values["sample_fps"]
    previous = -1.
    frames = []
    segments = []
    current = None
    barriers = []
    eps = 1e-9

    def finish():
        if (current and current["count"] >= values["min_control_frames"]
                and current["last"] - current["start"] + eps >= values["min_control_sec"]):
            segments.append(current)

    for record in frame_records:
        time = record["time_sec"]
        _validate_number(time, "frame time_sec")
        if time <= previous:
            raise ValueError("Frame times must be strictly increasing")
        if not lower <= time < whistle_time_sec:
            previous = time
            continue
        balls = record["balls"]
        state = "no_ball"
        rim_hit = False
        if len(balls) > 1:
            state = "contested"
        elif len(balls) == 1:
            box = np.asarray(balls[0], dtype=float)
            center = (box[:2] + box[2:]) / 2
            contacts = {}
            for player in record["players"]:
                if player.get("is_referee") or player.get("team") == "referee":
                    continue
                bounds = np.asarray(player["xyxy"], dtype=float)
                size = bounds[2:] - bounds[:2]
                gap = np.maximum(0, np.maximum(bounds[:2] - center, center - bounds[2:]))
                if np.all(size > 0) and np.linalg.norm(gap / size) <= values["contact_distance"]:
                    contacts[player["track_id"]] = player.get("team")
            state = next(iter(contacts.values())) if len(contacts) == 1 else "contested"
            if not contacts:
                state = "free_ball"
            elif state not in TEAMS:
                state = "contested"
            if state == "free_ball":
                rim_hit = any(rim[0] <= center[0] <= rim[2] and rim[1] <= center[1] <= rim[3]
                              for rim in record.get("rims", ()))
        if record.get("scene_cut"):
            barriers.append((time, "scene_cut"))
        elif rim_hit:
            barriers.append((time, "rim_restart"))
        if current and (state != current["team"] or record.get("scene_cut")
                        or time - previous > 1.5 * step + eps):
            finish()
            current = None
        if state in TEAMS:
            if current is None:
                current = {"team": state, "start": time, "last": time, "count": 0}
            current.update(last=time, count=current["count"] + 1)
        frames.append((time, state))
        previous = time
    finish()

    timeline = []
    for i, (time, state) in enumerate(frames):
        next_time = frames[i + 1][0] if i + 1 < len(frames) else whistle_time_sec
        end = min(next_time, time + step) if next_time - time > 1.5 * step + eps else next_time
        if timeline and timeline[-1]["state"] == state and abs(timeline[-1]["end_sec"] - time) <= eps:
            timeline[-1]["end_sec"] = end
        else:
            timeline.append({"start_sec": time, "end_sec": end, "state": state})
    uncertain = sum(state not in TEAMS for _, state in frames) / max(1, len(frames))
    evidence = {"lookback_start_sec": lower, "frame_count": len(frames), "team_timeline": timeline,
                "attacking_team": None, "boundary_reason": "insufficient_control_evidence",
                "uncertain_ratio": uncertain, "selected_rule": "unknown"}
    if not segments:
        return PossessionSuggestion(None, "ai_possession", None, evidence)
    latest = segments[-1]
    team = latest["team"]
    evidence["attacking_team"] = team
    trailing = [state for time, state in frames if time > latest["last"]]
    if (uncertain > values["max_uncertain_ratio"] or any(s not in (team, "free_ball", "no_ball") for s in trailing)
            or whistle_time_sec - latest["last"] > values["max_pass_gap_sec"] + step
            or any(time > latest["last"] for time, _ in barriers)):
        return PossessionSuggestion(None, "ai_possession", None, evidence)
    start = latest["start"]
    reason = "window_start"
    barrier = next(((time, why) for time, why in reversed(barriers) if time <= start), None)
    for earlier in reversed(segments[:-1]):
        if barrier and earlier["last"] < barrier[0]:
            reason = barrier[1]
            break
        if earlier["team"] != team:
            reason = "opponent_control"
            break
        gap = max(0., start - earlier["last"] - step)
        if gap > values["max_dead_gap_sec"] + eps:
            reason = "dead_gap"
            break
        if gap > values["max_pass_gap_sec"] + eps:
            reason = "pass_gap"
            break
        if any(state not in (team, "free_ball", "no_ball")
               for time, state in frames if earlier["last"] < time < start):
            reason = "uncertain_gap"
            break
        start = earlier["start"]
    else:
        if barrier:
            reason = barrier[1]
    if start > whistle_time_sec - values["min_lead_sec"]:
        return PossessionSuggestion(None, "ai_possession", None, evidence)
    evidence.update(boundary_reason=reason, selected_rule="team_possession")
    return PossessionSuggestion(start, "ai_possession", .95 - .35 * uncertain, evidence)
