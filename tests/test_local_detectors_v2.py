"""WO-016 CPU detector regressions with real WAV and FFmpeg H.264 fixtures."""

import subprocess
import wave

import numpy as np
import pytest

from app.detectors import (DetectorInfo, MediaContext, NarrowbandWhistleDetector,
                           VideoMotionStartDetector, WhistleCandidate, WhistleDetector,
                           run_detection_pipeline)


def wav(tmp_path, samples):
    path = tmp_path / "合成 哨声.wav"
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        stream.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
    return MediaContext(path, len(samples) / 16000)


def test_stable_whistle_rejects_crowd_and_pitch_jumps(tmp_path):
    rng = np.random.default_rng(16)
    rate = 16000
    signal = rng.normal(0, .003, 6 * rate)
    signal[:rate] += rng.normal(0, .15, rate)
    # Alternate random peaks from two separated frequency ranges every 16 ms.
    for i in range(90):
        frequency = rng.uniform(2450, 2700) if i % 2 == 0 else rng.uniform(4100, 4400)
        start = 2 * rate + i * 256
        signal[start:start + 256] += .24 * np.sin(2 * np.pi * frequency * np.arange(256) / rate)
    start, stop = int(4.4 * rate), int(4.9 * rate)
    signal[start:stop] += .25 * np.sin(2 * np.pi * 3200 * np.arange(stop - start) / rate)
    ctx = wav(tmp_path, signal)
    detector = NarrowbandWhistleDetector()
    hit, = detector.detect(ctx)
    assert hit.whistle_time_sec == pytest.approx(4.4, abs=.06)
    assert hit.peak_freq_hz == pytest.approx(3200, abs=35)
    assert hit.evidence["tonality"] >= .42
    assert hit.evidence["noise_floor_rms"] > 0
    assert hit.evidence["freq_std_hz"] < 40
    unchecked = detector.detect(ctx, {"max_freq_jump_hz": 2400, "min_tonality": 0})
    assert any(1.9 <= item.whistle_time_sec <= 2.1 for item in unchecked)


@pytest.mark.parametrize("amplitude", [.03, .009])
def test_quiet_tone_and_explicit_rms_floor(tmp_path, amplitude):
    rate = 16000
    signal = np.random.default_rng(7).normal(0, .001, 2 * rate)
    start, end = int(.8 * rate), int(1.3 * rate)
    signal[start:end] += amplitude * np.sin(2 * np.pi * 3200 * np.arange(end - start) / rate)
    ctx = wav(tmp_path, signal)
    detector = NarrowbandWhistleDetector()
    hit, = detector.detect(ctx)
    assert hit.whistle_time_sec == pytest.approx(.8, abs=.075)
    assert hit.evidence["noise_floor_rms"] == pytest.approx(.001, abs=.0003)
    assert detector.detect(ctx, {"min_rms": .04}) == []
    if amplitude < .01:
        assert detector.detect(ctx, {"adaptive_noise_floor": False}) == []


def test_tonality_rejects_diffuse_whistle_band(tmp_path):
    rng = np.random.default_rng(6)
    spectrum = np.fft.rfft(rng.normal(size=16000))
    frequencies = np.fft.rfftfreq(16000, 1 / 16000)
    spectrum[(frequencies < 2500) | (frequencies > 4300)] = 0
    band_noise = np.fft.irfft(spectrum)
    ctx = wav(tmp_path, .4 * band_noise / np.max(np.abs(band_noise)))
    detector = NarrowbandWhistleDetector()
    params = {"max_freq_jump_hz": 2200}
    assert detector.detect(ctx, params) == []
    assert detector.detect(ctx, params | {"min_tonality": 0})


@pytest.fixture
def video(tmp_path):
    def build(scenario):
        yy, xx = np.indices((90, 160))
        frames = []
        for i in range(200):
            time = i / 20
            if scenario in ("court", "reverse"):
                if time < 3.5:
                    x = 28 + 5 * np.sin(2 * np.pi * time)
                elif time < 7.5:
                    x = 28 + (time - 3.5) * 20.5
                else:
                    x = 110 + 5 * np.sin(2 * np.pi * time)
                if scenario == "reverse":
                    x = 160 - x
                frame = np.where((abs(xx - x) < 17) & (20 < yy) & (yy < 71), 220, 60)
            elif scenario in ("black", "white"):
                if 3 <= time < 3.6:
                    frame = np.full_like(xx, 0 if scenario == "black" else 255)
                else:
                    frame = 85 + 50 * (((xx - 2 * i) // 10 + yy // 10) % 2)
            else:
                frame = 85 + 50 * (((xx - 2 * i) // 10 + yy // 10) % 2)
            frames.append(frame.astype(np.uint8).tobytes())
        path = tmp_path / f"合成 {scenario}.mp4"
        proc = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "rawvideo",
             "-pix_fmt", "gray", "-s", "160x90", "-r", "20", "-i", "pipe:0",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)],
            input=b"".join(frames), capture_output=True, timeout=30,
        )
        assert proc.returncode == 0, proc.stderr.decode(errors="replace")
        return MediaContext(path, 10, fps=20, has_audio=False)
    return build


@pytest.mark.parametrize("scenario", ["court", "reverse"])
def test_court_transition_detects_start_before_completion(video, scenario):
    result = VideoMotionStartDetector().detect(video(scenario), 8.5)
    assert result.suggested_start_sec == pytest.approx(3.5, abs=1.49)
    assert result.start_source == "ai_possession"
    assert result.evidence["selected_rule"] == "court_transition"
    transition, = result.evidence["court_transitions"]
    assert transition["end_sec"] > 7
    initial, final = transition["start_x_centroid"], transition["end_x_centroid"]
    assert (initial < .35 and final > .65) if scenario == "court" else (initial > .65 and final < .35)


@pytest.mark.parametrize("scenario", ["black", "white"])
def test_fade_selects_return_to_live_motion(video, scenario):
    result = VideoMotionStartDetector().detect(video(scenario), 8)
    assert result.suggested_start_sec == pytest.approx(3.6, abs=.4)
    assert result.evidence["selected_rule"] == "fade_transition"
    transition, = result.evidence["fade_transitions"]
    assert transition["start_sec"] == pytest.approx(3, abs=.25)


def test_uniform_motion_still_falls_back(video):
    class FixedWhistle(WhistleDetector):
        info = DetectorInfo("test_fixed", "1", "whistle", "test")

        def detect(self, ctx, params=None, on_progress=None):
            return [WhistleCandidate(8.5, .25, .9)]

    ctx = video("uniform")
    detector = VideoMotionStartDetector()
    assert detector.detect(ctx, 8.5).suggested_start_sec is None
    event, = run_detection_pipeline(ctx, FixedWhistle(), detector, pre_roll_sec=2)
    assert event.start_source == "fallback" and event.suggested_start_sec == 6.5
