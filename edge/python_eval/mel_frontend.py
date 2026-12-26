"""frame_mn10_mel_v1. All time axes are last."""
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class MelFrontendConfig:
    sample_rate: int = 16000
    preemphasis: float = 0.97
    pad_mode: str = "reflect"
    pad_left: int = 256
    pad_right: int = 256
    n_fft: int = 512
    win_length: int = 400
    window_type: str = "hann_symmetric_zero_padded"
    hop_length: int = 160
    n_mels: int = 128
    fmin: float = 0.0
    fmax: float = 7000.0
    mel_scale: str = "kaldi_htk"
    log_eps: float = 1e-7
    log_offset: float = 4.5
    log_scale: float = 5.0


FRAME_MN10_CONFIG = MelFrontendConfig()


def build_hann_window(config=FRAME_MN10_CONFIG):
    left = (config.n_fft - config.win_length) // 2
    return np.pad(np.hanning(config.win_length), (left, config.n_fft - config.win_length - left)).astype(np.float32)


def build_kaldi_mel_filterbank(config=FRAME_MN10_CONFIG):
    def mel(f):
        return 1127.0 * np.log(1.0 + f / 700.0)

    delta = (mel(config.fmax) - mel(config.fmin)) / (config.n_mels + 1)
    anchors = float(mel(config.fmin)) + np.arange(config.n_mels + 2, dtype=np.float32)[:, None] * float(delta)
    left, center, right = anchors[:-2], anchors[1:-1], anchors[2:]
    freq = np.arange(config.n_fft // 2, dtype=np.float32) * (config.sample_rate / config.n_fft)
    # Round log to float32 before scaling, as in the exported Kaldi weights.
    bins = 1127.0 * np.log(1.0 + freq / 700.0, dtype=np.float64).astype(np.float32)
    weights = np.minimum((bins - left) / (center - left), (right - bins) / (right - center))
    return np.pad(np.maximum(weights, 0), ((0, 0), (0, 1))).astype(np.float32)


def compute_log_mel(waveform: np.ndarray, config=FRAME_MN10_CONFIG):
    x = np.asarray(waveform, dtype=np.float32)
    if x.ndim != 1 or x.size < 2 or not np.isfinite(x).all():
        raise ValueError("Expected finite mono PCM with at least two samples")
    y = np.pad(x[1:] - config.preemphasis * x[:-1],
               (config.pad_left, config.pad_right), mode=config.pad_mode)
    frames = np.lib.stride_tricks.sliding_window_view(y, config.n_fft)[::config.hop_length]
    spectrum = np.fft.rfft(frames * build_hann_window(config))
    power = spectrum.real ** 2 + spectrum.imag ** 2
    mel = build_kaldi_mel_filterbank(config) @ power.T
    normalized = (np.log(np.maximum(mel, config.log_eps)) + config.log_offset) / config.log_scale
    return np.ascontiguousarray(normalized, dtype=np.float32)


def to_b1ft(mel):
    if mel.ndim != 2 or mel.shape[0] != 128:
        raise ValueError("Expected [128, T]")
    return np.ascontiguousarray(mel[None, None], dtype=np.float32)
