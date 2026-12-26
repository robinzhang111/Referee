"""Seeded event-relative noise mixing and PCM16 audio I/O."""
import argparse
import json
import subprocess
import wave
from pathlib import Path
from typing import Sequence

import numpy as np

SNR_LEVELS = (-5., 0., 5., 10.)
RATE = 16000


def mix_at_snr(clean: np.ndarray, noise: np.ndarray, snr_db: float, *,
               event_times_sec: Sequence[float] = (), sample_rate: int = RATE,
               event_window_sec: float = 0.25, seed: int = 42) -> np.ndarray:
    clean, noise = (np.asarray(x, dtype=np.float32) for x in (clean, noise))
    if any(x.ndim != 1 or not x.size or not np.isfinite(x).all() for x in (clean, noise)):
        raise ValueError("Expected nonempty finite mono audio")
    if len(noise) > len(clean):
        start = np.random.default_rng(seed).integers(len(noise) - len(clean) + 1)
        noise = noise[start:start + len(clean)]
    elif len(noise) < len(clean):
        noise = np.resize(noise, len(clean))
    if not noise.any():
        return clean.copy()
    active = np.zeros(len(clean), dtype=bool)
    for t in event_times_sec:
        active[max(0, round(t * sample_rate)):max(0, round((t + event_window_sec) * sample_rate))] = True

    def rms(samples):
        return max(1e-12, np.sqrt(np.mean(samples.astype(np.float64) ** 2)).item())

    gain = rms(clean[active] if active.any() else clean) / (rms(noise) * 10 ** (snr_db / 20))
    return np.clip(clean + gain * noise, -1, 1).astype(np.float32)


def read_audio(path):
    try:
        with wave.open(str(path), "rb") as f:
            if (f.getnchannels(), f.getsampwidth(), f.getframerate()) == (1, 2, RATE):
                return np.frombuffer(f.readframes(f.getnframes()), "<i2").astype(np.float32) / 32768
    except (wave.Error, EOFError):
        pass
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-ac", "1",
           "-ar", str(RATE), "-f", "f32le", "-"]
    return np.clip(np.frombuffer(subprocess.check_output(cmd), "<f4"), -1, 1)


def write_wav(path, samples):
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, RATE, 0, "NONE", ""))
        f.writeframes(np.clip(np.rint(samples * 32768), -32768, 32767).astype("<i2").tobytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio", "--clean", required=True)
    parser.add_argument("--noise-audio", "--noise", required=True)
    parser.add_argument("--event-times", nargs="*", type=float, default=[])
    parser.add_argument("--snr-levels", type=float, nargs="+", default=SNR_LEVELS)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    clean, noise = read_audio(args.audio), read_audio(args.noise_audio)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    files = []
    for snr in args.snr_levels:
        path = args.output_dir / f"mix_{snr:g}dB.wav"
        write_wav(path, mix_at_snr(clean, noise, snr, seed=args.seed, event_times_sec=args.event_times))
        files.append(dict(snr_db=snr, path=path.name))
    manifest = dict(audio=args.audio, noise_audio=args.noise_audio, seed=args.seed,
                    event_times_sec=args.event_times, files=files)
    (args.output_dir / "mix_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
