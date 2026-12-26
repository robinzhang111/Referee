"""16 kHz mono reference. Each call starts a fresh stream and preserves its length."""
import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from .noise_mixer import RATE, mix_at_snr

HOP = 160
FFT = 512
DELAY = 5
MODES = ("none", "agc", "agc_dereverb")


@dataclass(frozen=True)
class FrontendConfig:
    target_rms: float = .1
    max_gain: float = 4
    highpass_hz: float = 250
    attack: float = np.exp(-.01 / .02)
    release: float = np.exp(-.01 / .2)
    decay: float = .88
    beta: float = .03
    floor: float = .35

    def float32(self):
        return FrontendConfig(**{key: np.float32(value) for key, value in asdict(self).items()})


WINDOW = np.hanning(FFT + 1)[:-1].astype(np.float32)
# Each output block has the same overlap pattern, including at stream startup.
NORM = np.pad(WINDOW ** 2, (0, 4 * HOP - FFT)).reshape(4, HOP).sum(axis=0)


def _biquad(hz):
    k = np.tan(np.pi * float(hz) / RATE)
    b0 = 1 / (1 + np.sqrt(2) * k + k * k)
    return np.float32([b0, 2 * (k * k - 1) * b0, (1 - np.sqrt(2) * k + k * k) * b0])


def synthesize_rir(rt60_sec: float, sample_rate: int = 16000,
                   direct_to_reverb_db: float = 0.0, seed: int = 42) -> np.ndarray:
    if not np.isfinite(rt60_sec) or rt60_sec <= 0 or sample_rate <= 0 or not np.isfinite(direct_to_reverb_db):
        raise ValueError("Expected positive RT60 and sample rate and finite DRR")
    n = max(1, round(rt60_sec * sample_rate))
    tail = np.random.default_rng(seed).standard_normal(n, dtype=np.float32)
    tail *= np.exp(-np.log(1000) * np.arange(n) / (rt60_sec * sample_rate))
    tail /= np.linalg.norm(tail)
    rir = np.concatenate(([10 ** (direct_to_reverb_db / 20)], tail)).astype(np.float32)
    return rir / np.linalg.norm(rir)


def apply_rir(waveform: np.ndarray, rir: np.ndarray) -> np.ndarray:
    x, h = (np.asarray(a, np.float32) for a in (waveform, rir))
    if x.ndim != 1 or h.ndim != 1 or not h.size or not np.isfinite(h).all() or not np.isfinite(x).all():
        raise ValueError("Expected finite mono audio and a nonempty RIR")
    if not x.size or not x.any():
        return x.copy()
    size = 1 << (len(x) + len(h) - 2).bit_length()
    y = np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(h, size), size)[:len(x)]
    energy = np.linalg.norm(y)
    if energy:
        y *= min(np.linalg.norm(x) / energy, 1 / np.max(np.abs(y)))
    return np.clip(y, -1, 1).astype(np.float32)


def apply_frontend(waveform, mode, config=None):
    """Pad the final hop and trim, retaining the causal OLA delay."""
    x = np.asarray(waveform, np.float32)
    if mode not in MODES or x.ndim != 1 or not np.isfinite(x).all():
        raise ValueError("Expected finite mono audio, a supported mode")
    if mode == "none" or not len(x):
        return x.copy()

    cfg = config if isinstance(config, FrontendConfig) else FrontendConfig(**(config or {}))
    if not (0 < cfg.target_rms <= 1 and 0 < cfg.max_gain < np.inf and
            0 < cfg.highpass_hz < RATE / 2 and 0 <= cfg.beta < np.inf and
            0 <= cfg.attack < 1 and 0 <= cfg.release < 1 and 0 <= cfg.decay < 1 and 0 <= cfg.floor <= 1):
        raise ValueError("Invalid gain or spectral parameters")
    cfg = cfg.float32()
    b0, a1, a2 = _biquad(cfg.highpass_hz)
    pcm = np.pad(x, (0, -len(x) % HOP))
    z1 = z2 = np.float32(0)
    for i, sample in enumerate(pcm):
        u = b0 * sample
        y = u + z1
        z1 = z2 - 2 * u - a1 * y
        z2 = u - a2 * y
        pcm[i] = y

    gain = np.float32(1)
    history = np.zeros(FFT, np.float32)
    ola = np.zeros(FFT, np.float32)
    tail = np.zeros(FFT // 2 + 1, np.float32)
    delay_ring = np.zeros((DELAY, len(tail)), np.float32)
    weight = (1 - cfg.decay) * cfg.decay ** DELAY
    for index, hop in enumerate(pcm.reshape(-1, HOP)):
        rms = np.sqrt(np.mean(hop * hop))
        desired = min(cfg.max_gain, cfg.target_rms / max(rms, np.float32(1e-8)))
        alpha = cfg.attack if desired < gain else cfg.release
        gain += (1 - alpha) * (desired - gain)
        np.clip(hop * gain, -1, 1, out=hop)
        if mode == "agc_dereverb":
            history[:-HOP] = history[HOP:]
            history[-HOP:] = hop
            spectrum = np.fft.rfft(history * WINDOW).astype(np.complex64)
            power = spectrum.real ** 2 + spectrum.imag ** 2
            delayed = delay_ring[index % DELAY]
            tail = cfg.decay * tail + weight * delayed
            delayed[:] = power
            mask = np.maximum(cfg.floor, 1 - cfg.beta * tail / (power + np.float32(1e-8)))
            ola += np.fft.irfft(spectrum * mask).astype(np.float32) * WINDOW
            np.clip(ola[:HOP] / NORM, -1, 1, out=hop)
            ola[:-HOP] = ola[HOP:]
            ola[-HOP:] = 0
    if mode == "agc_dereverb":
        # Spectral masking can leak into the initial zero padding.
        pcm[:FFT - HOP] = 0
    return pcm[:len(x)]


def synthetic_whistles():
    times = [1., 4., 7.]
    pcm = np.zeros(10 * RATE, np.float32)
    t = np.arange(4000) / RATE
    for onset, freq in zip(times, (2800, 3400, 4000)):
        start = round(onset * RATE)
        pcm[start:start + len(t)] = .2 * np.sin(2 * np.pi * freq * t)
    return pcm, times


def export_frontend_golden(output_dir: Path, seed: int = 42):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    pcm, gt = synthetic_whistles()
    noise = np.random.default_rng(seed).standard_normal(len(pcm), dtype=np.float32)
    mixed = mix_at_snr(apply_rir(pcm, synthesize_rir(.8, seed=seed)), noise, 5, event_times_sec=gt)
    mixed.astype("<f4").tofile(output_dir / "input_pcm.bin")
    for mode in MODES[1:]:
        apply_frontend(mixed, mode).astype("<f4").tofile(output_dir / f"out_{mode}.bin")
    params = dict(seed=seed, rt60_sec=.8, direct_to_reverb_db=0, snr_db=5, samples=len(pcm),
                  dtype="<f4", sample_rate=RATE, hop=HOP, delay_frames=DELAY,
                  biquad=list(_biquad(FrontendConfig().highpass_hz)), **asdict(FrontendConfig().float32()),
                  fft_size=FFT, window="periodic_hann", eps=1e-8, dereverb_delay_samples=FFT - HOP)
    (output_dir / "frontend_golden.json").write_text(json.dumps(params, indent=2, default=float), "utf8")
