import json

import numpy as np
import pytest

from app.detectors import (ByteTrackLite, DetectorInfo, MediaContext, OnnxPossessionStartDetector,
                           PossessionStartDetector, WasbBallDetector, WhistleCandidate,
                           WhistleDetector, assign_teams_to_tracks, extract_jersey_color,
                           infer_team_possession_start, run_detection_pipeline)
from app.detectors import possession_onnx


def test_bytetrack_crossing_occlusion_and_low_confidence():
    tracker = ByteTrackLite()
    for frame in range(10):
        a = ([frame * 4, 0, frame * 4 + 16, 30], .25 if frame == 6 else .9, 0)
        b = ([42 - frame * 4, 1, 58 - frame * 4, 31], .9, 0)
        detections = [b] if frame in (4, 5) else ([b, a] if frame % 2 else [a, b])
        tracked = {box.xyxy: box.track_id for box in tracker.update(detections)}
        assert tracked[tuple(b[0])] == 2
        if frame not in (4, 5):
            assert tracked[tuple(a[0])] == 1
    assert not ByteTrackLite().update([a[:1] + (.25, 0)])
    tracker = ByteTrackLite(track_buffer_frames=1)
    old, = tracker.update([a])
    tracker.update([])
    tracker.update([])
    new, = tracker.update([a])
    assert new.track_id != old.track_id


def test_jersey_torso_and_majority():
    frame = np.full((60, 90, 3), 120, dtype=np.uint8)
    frame[12:33, 7:23] = [230, 20, 15]
    frame[12:33, 67:83] = [20, 40, 225]
    red = extract_jersey_color(frame, [0, 0, 30, 60])
    blue = extract_jersey_color(frame, [60, 0, 90, 60])
    teams = assign_teams_to_tracks({1: [red] * 4, 2: [blue] * 4,
                                    3: [red, blue, blue, red], 4: [red]})
    assert {teams[1], teams[2]} == {"team_a", "team_b"}
    assert teams[3] == teams[4] == "unknown"
    assert set(assign_teams_to_tracks({1: [red] * 4, 2: [red + 1] * 4}).values()) == {"unknown"}
    assert extract_jersey_color(frame, [110, 0, 120, 40]) is None


PLAYERS = [{"xyxy": [0, 0, 10, 20], "track_id": 1, "team": "team_b"},
           {"xyxy": [30, 0, 40, 20], "track_id": 2, "team": "team_a"},
           {"xyxy": [60, 0, 70, 20], "track_id": 3, "team": "team_a"}]
BALLS = [[4, 8, 6, 10], [34, 8, 36, 10], [64, 8, 66, 10], [48, 8, 50, 10]]


def frames(end, choice):
    return [{"time_sec": i / 10, "players": PLAYERS,
             "balls": [] if (ball := choice(i / 10)) is None else [BALLS[ball]]}
            for i in range(round(end * 10))]


def test_turnover_and_same_team_pass():
    records = frames(11, lambda t: 0 if t < 4 else None if t < 4.5 else
                     1 if t < 7 else 3 if t < 7.8 else 2)
    result = infer_team_possession_start(records, 11, {"sample_fps": 10})
    assert result.suggested_start_sec == 4.5 and result.start_source == "ai_possession"
    assert result.evidence["boundary_reason"] == "opponent_control"
    assert result.evidence["attacking_team"] == "team_a"
    timeline = result.evidence["team_timeline"]
    assert [r["state"] for r in timeline] == ["team_b", "no_ball", "team_a", "free_ball", "team_a"]
    assert timeline[0] == {"start_sec": 0., "end_sec": 4., "state": "team_b"}
    assert all(a["end_sec"] == b["start_sec"] for a, b in zip(timeline, timeline[1:]))
    assert timeline[-1]["end_sec"] == 11
    json.dumps(result.evidence)


@pytest.mark.parametrize("boundary", ["scene_cut", "dead_gap", "rim_restart"])
def test_explicit_boundaries(boundary):
    if boundary == "scene_cut":
        records = frames(8, lambda t: 1)
        records[30]["scene_cut"] = True
        expected = 3
    elif boundary == "dead_gap":
        records = frames(10, lambda t: 1 if t < 2.5 else None if t < 6 else 2)
        expected = 6
    else:
        records = frames(8, lambda t: 1 if t < 3 else 3 if t < 3.5 else 2)
        records[30]["rims"] = [[45, 5, 54, 12]]
        expected = 3.5
    result = infer_team_possession_start(records, records[-1]["time_sec"] + .1, {"sample_fps": 10})
    assert result.suggested_start_sec == expected
    assert result.evidence["boundary_reason"] == boundary


@pytest.mark.parametrize("state", ["no_ball", "contested", "unknown_team"])
def test_uncertain_team_falls_back(tmp_path, state):
    records = frames(8, lambda t: None if state == "no_ball" else 1)
    for record in records:
        if state == "contested":
            record["players"] = PLAYERS + [dict(PLAYERS[1], track_id=9, team="team_b")]
        elif state == "unknown_team":
            record["players"] = [dict(p, team="unknown") for p in PLAYERS]

    class Whistle(WhistleDetector):
        info = DetectorInfo("test_whistle", "1", "whistle", "Test whistle")

        def detect(self, ctx, params=None, on_progress=None):
            return [WhistleCandidate(8, .2, .9)]

    class Possession(PossessionStartDetector):
        info = DetectorInfo("test_team", "1", "possession", "Test team")

        def detect(self, ctx, whistle_time_sec, params=None, on_progress=None):
            return infer_team_possession_start(records, whistle_time_sec, {"sample_fps": 10})

    event, = run_detection_pipeline(MediaContext(tmp_path / "synthetic.mp4", 8),
                                    Whistle(), Possession(), pre_roll_sec=2)
    assert event.start_source == "fallback" and event.suggested_start_sec == 6
    assert event.evidence["raw_possession_evidence"]["team_timeline"][0]["state"] == (
        "no_ball" if state == "no_ball" else "contested")


def constant_onnx(path, input_shape, array):
    """Encode a Constant graph in ONNX protobuf format without an exporter dependency."""
    def varint(n):
        return bytes([(n & 127) | 128]) + varint(n >> 7) if n >= 128 else bytes([n])

    def number(field, value):
        return varint(field << 3) + varint(value)

    def message(field, value):
        if isinstance(value, str):
            value = value.encode()
        return varint((field << 3) | 2) + varint(len(value)) + value

    def info(name, dims):
        shape = b"".join(message(1, number(1, d)) for d in dims)
        return message(1, name) + message(2, message(1, number(1, 1) + message(2, shape)))

    tensor = (b"".join(number(1, d) for d in array.shape) + number(2, 1)
              + message(9, array.astype("<f4").tobytes()))
    attribute = message(1, "value") + message(5, tensor) + number(20, 4)
    node = message(2, "output") + message(4, "Constant") + message(5, attribute)
    graph = (message(1, node) + message(2, "tiny") + message(11, info("input", input_shape))
             + message(12, info("output", array.shape)))
    path.write_bytes(number(1, 8) + message(7, graph) + message(8, number(2, 13)))


def test_real_onnx_wasb_fills_ball_and_referee_does_not_compete(tmp_path, monkeypatch):
    main, ball = tmp_path / "possession_det.onnx", tmp_path / "wasb_ball.onnx"
    # Referee overlaps the ball. It must contribute neither colors nor contact.
    rows = [[0, 0, 10, 30, .9, 0], [20, 0, 30, 30, .9, 0], [0, 0, 6, 30, .99, 2]]
    constant_onnx(main, [1, 3, 32, 32], np.array(rows))
    main.with_suffix(".meta.json").write_text(json.dumps({
        "input_width": 32, "input_height": 32, "ball_class_ids": [1], "player_class_ids": [0],
        "referee_class_ids": [2], "rim_class_ids": [3],
    }))
    heat = np.zeros((1, 3, 8, 8))
    heat[0, :2, 0, 7] = .99
    heat[0, 2, 3, 1] = .8
    constant_onnx(ball, [1, 9, 16, 16], heat)
    ball.with_suffix(".meta.json").write_text('{"input_width":16,"input_height":16}')
    frame = np.zeros((32, 32, 3), dtype=np.uint8)
    frame[:, :10] = [230, 20, 15]
    frame[:, 20:30] = [20, 40, 225]
    monkeypatch.setattr(possession_onnx, "iter_video_frames",
                        lambda *a: ((i / 8, frame) for i in range(32)))
    monkeypatch.setenv("REFEREE_MODELS_DIR", str(tmp_path / "missing"))
    ctx = MediaContext(tmp_path / "video.mp4", 4)
    params = {"model_path": str(main), "intra_op_num_threads": 1}
    detector = OnnxPossessionStartDetector()
    assert detector.detect(ctx, 4, params).suggested_start_sec is None
    fused = detector.detect(ctx, 4, params | {"wasb_model_path": str(ball)})
    assert fused.suggested_start_sec == .25
    assert fused.evidence["wasb_frames"] == 30
    assert fused.evidence["attacking_team"] in ("team_a", "team_b")
    assert len(fused.evidence["team_timeline"]) == 2
    assert WasbBallDetector(tmp_path / "absent.onnx").detect(frame) is None
    with pytest.raises(RuntimeError, match="WASB weights missing"):
        WasbBallDetector(tmp_path / "absent.onnx", required=True).detect(frame)

    constant_onnx(main, [1, 3, 32, 32], np.array(rows + [[4, 12, 8, 16, .9, 1]]))
    primary = detector.detect(ctx, 4, params | {"wasb_model_path": str(ball)})
    assert primary.suggested_start_sec == 0 and primary.evidence["wasb_frames"] == 0
