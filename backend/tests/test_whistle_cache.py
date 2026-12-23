import os
from types import SimpleNamespace

import numpy as np
import pytest

from app.detectors import whistle_onnx
from app.detectors.onnx_audio import hysteresis_candidates
from app.detectors.schemas import MediaContext
from app.detectors.whistle_hybrid import HybridWhistleDetector


@pytest.fixture
def rig(tmp_path, monkeypatch):
    directory = tmp_path / "scores"
    monkeypatch.setenv("REFEREE_WHISTLE_CACHE_DIR", str(directory))
    monkeypatch.delenv("REFEREE_DISABLE_WHISTLE_CACHE", raising=False)
    media = tmp_path / "video.mp4"
    media.write_bytes(b"original audio")
    model = tmp_path / "frame_mn10.onnx"
    model.write_bytes(b"weights")
    model.with_suffix(".meta.json").write_text(
        '{"input_kind":"waveform","output_activation":"prob","frame_step_sec":0.25,'
        '"target_class_indices":[0]}', encoding="utf-8",
    )
    calls = {"session": 0, "decode": 0, "run": 0}

    def chunks(path, sample_rate, chunk_sec, overlap, duration, ffmpeg, **seek):
        calls["decode"] += 1
        yield 0, np.ones(round(duration * sample_rate), dtype=np.float32)

    def run(names, inputs):
        calls["run"] += 1
        return [np.array([[[.05, .05], [.70, .80], [.60, .80], [.05, .05]]])]

    def create_session(*args):
        calls["session"] += 1
        return SimpleNamespace(
            get_inputs=lambda: [SimpleNamespace(name="audio", type="tensor(float)", shape=[1, 32000])],
            get_outputs=lambda: [SimpleNamespace(name="scores")],
            run=run,
        )

    monkeypatch.setattr(whistle_onnx, "create_session", create_session)
    monkeypatch.setattr(whistle_onnx, "iter_audio_chunks", chunks)
    params = dict(model_path=str(model), chunk_sec=1., chunk_overlap_sec=0.)
    return SimpleNamespace(detector=whistle_onnx.FrameMN10WhistleDetector(),
                           ctx=MediaContext(media, 1.), model=model, directory=directory,
                           params=params, calls=calls)


def test_threshold_changes_reuse_curve_and_preserve_candidates(rig, monkeypatch):
    detect = rig.detector.detect
    expected = detect(rig.ctx, rig.params)
    assert [hit.whistle_time_sec for hit in expected] == [.25]
    assert len(list(rig.directory.glob("*.npz"))) == 1
    assert detect(rig.ctx, rig.params | {"onset_threshold": .75}) == []
    assert detect(rig.ctx, rig.params) == expected
    hybrid = HybridWhistleDetector()
    monkeypatch.setattr(hybrid.baseline, "detect", lambda *_: [])
    assert [hit.whistle_time_sec for hit in hybrid.detect(rig.ctx, rig.params)] == [.25]
    assert rig.calls == {"session": 1, "decode": 1, "run": 1}


def test_file_model_window_index_and_preprocessing_changes_invalidate(rig):
    detect = rig.detector.detect
    detect(rig.ctx, rig.params)
    stat = rig.ctx.media_path.stat()
    rig.ctx.media_path.write_bytes(b"Original audio")
    os.utime(rig.ctx.media_path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    detect(rig.ctx, rig.params)
    os.utime(rig.ctx.media_path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    detect(rig.ctx, rig.params)
    rig.model.write_bytes(b"Weights")
    detect(rig.ctx, rig.params)
    detect(rig.ctx, rig.params | {"search_windows": [(.1, .9)]})
    detect(rig.ctx, rig.params | {"search_windows": [(.5, .9), (.1, .5)]})
    detect(rig.ctx, rig.params | {"target_class_indices": [1]})
    detect(rig.ctx, rig.params | {"gain": 2.})
    assert rig.calls["run"] == 7


def test_corrupt_entry_recovers_and_disable_bypasses_cache(rig, monkeypatch):
    detect = rig.detector.detect
    expected = detect(rig.ctx, rig.params)
    path, = rig.directory.glob("*.npz")
    path.write_bytes(b"truncated")
    assert detect(rig.ctx, rig.params) == expected
    assert detect(rig.ctx, rig.params) == expected
    np.savez_compressed(path, times_sec=np.array([.2, .1]), probs=np.array([.5, .6]),
                        duration_sec=1., sample_step_sec=.25)
    assert detect(rig.ctx, rig.params) == expected
    assert rig.calls["run"] == 3
    saved = path.read_bytes()
    monkeypatch.setenv("REFEREE_DISABLE_WHISTLE_CACHE", "1")
    assert detect(rig.ctx, rig.params) == expected
    assert rig.calls["run"] == 4 and path.read_bytes() == saved
    assert not list(rig.directory.glob("*.tmp"))


def test_array_decoder_matches_cold_decoder_at_edges():
    times = [index * .1 for index in range(13)]
    probs = [.0, .6, .5, .6, .2, .19, .6, .2, 0., .0, .6, .8, .2]
    for gap in (0., .15):
        options = dict(onset_threshold=.6, offset_threshold=.2, merge_gap_sec=gap, sample_step_sec=.1)
        assert hysteresis_candidates(np.array(times), np.array(probs), 1.25, **options) == (
            hysteresis_candidates(times, probs, 1.25, **options)
        )
    assert hysteresis_candidates(np.array([]), np.array([]), 1.) == []


@pytest.mark.parametrize(("cores", "expected"), [(1, 1), (2, 1), (8, 4), (16, 4), (None, 1)])
def test_cpu_threads_are_bounded(monkeypatch, cores, expected):
    ort = SimpleNamespace(SessionOptions=SimpleNamespace,
                          InferenceSession=lambda path, sess_options, providers: sess_options)
    monkeypatch.setattr(whistle_onnx.importlib, "import_module", lambda _: ort)
    monkeypatch.setattr(whistle_onnx.os, "cpu_count", lambda: cores)
    assert whistle_onnx.create_session("model.onnx").intra_op_num_threads == expected
    assert whistle_onnx.create_session("model.onnx", 6).intra_op_num_threads == 6
