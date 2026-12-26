"""Compare frontends with one frozen detector and identical noisy inputs per cell."""
import argparse
import json
from pathlib import Path

import numpy as np

from .audio_frontend import MODES, apply_frontend, apply_rir, synthesize_rir, synthetic_whistles
from .eval_harness import decode_hysteresis, infer_audio, match_events, session
from .noise_mixer import RATE, mix_at_snr, read_audio
from .real_match_benchmark import background, load_tracks


def discover_matches(root, model):
    """Mine provisional labels on originals only, before any RIR or frontend."""
    tracks, anchors, backgrounds = {}, [], {}
    signatures = []
    span = 4 * RATE
    for path in sorted(root.rglob("*.mp4")):
        pcm = read_audio(path)
        times, probs, _ = infer_audio(model, pcm)
        game = path.relative_to(root).parts[0]
        for start in range(0, len(pcm) - span + 1, span):
            sec = start / RATE
            peak = float(probs[(times >= sec) & (times < sec + 4)].max(initial=0))
            clip = pcm[start:start + span]
            if peak < .1 and np.any(clip):
                backgrounds.setdefault(game, []).append((clip, str(path), sec, peak))

        for event in decode_hysteresis(times, probs, .5):
            t = event["time_sec"]
            center = round(t * RATE)
            if event["peak_prob"] < .65 or not 2 * RATE <= center <= len(pcm) - 2 * RATE:
                continue
            # Require a dominant whistle-band tone to exclude crowd peaks.
            burst = pcm[center - RATE // 2:center + RATE // 2]
            spectrum = np.abs(np.fft.rfft(burst[RATE // 4:3 * RATE // 4]))
            # The half-second FFT has 2 Hz bins.
            band = spectrum[1250:2151]
            if band.max() < .5 * spectrum.max() or not burst.any():
                continue
            # Overlapping camera exports may contain the very same whistle.
            signature = np.fft.rfft(burst / np.linalg.norm(burst), 2 * len(burst))
            if any(np.max(np.abs(np.fft.irfft(signature * prev.conj()))) > .5 for prev in signatures):
                continue
            signatures.append(signature)
            mid = f"{path.stem}@{t:.2f}"
            tracks[mid] = pcm[center - 2 * RATE:center + 2 * RATE], [2.]
            anchors.append(dict(track=mid, path=str(path), time_sec=t, peak_prob=event["peak_prob"],
                                frequency_hz=2500 + 2 * int(band.argmax()), game=game))

    if not tracks:
        raise ValueError("No qualifying whistle anchors")
    noises = {}
    for index, anchor in enumerate(anchors):
        pool = backgrounds.get(anchor["game"], [])
        if not pool:
            raise ValueError(f"No quiet background for {anchor['game']}")
        noise, path, start, peak = pool[index % len(pool)]
        noises[anchor["track"]] = noise
        anchor.update(noise_path=path, noise_start_sec=start, noise_peak=peak)
    return tracks, noises, anchors


def evaluate(tracks, model, rt60, snr, seed, synthetic, drr=0., noises=None, config=None):
    rows = []
    duration = sum(len(x) for x, _ in tracks.values()) / RATE
    if noises is None:
        noises = {}
        for mid, (pcm, _) in tracks.items():
            if synthetic:
                noises[mid] = np.random.default_rng(seed).standard_normal(len(pcm), dtype=np.float32)
            else:
                noises[mid], _ = background(tracks, mid)
    for seconds in rt60:
        rir = synthesize_rir(seconds, direct_to_reverb_db=drr, seed=seed)
        reverbed = {mid: apply_rir(pcm, rir) for mid, (pcm, _) in tracks.items()}
        for db in snr:
            counts = {mode: dict(tp=0, fp=0, fn=0) for mode in MODES}
            for mid, (pcm, gt) in tracks.items():
                mixed = mix_at_snr(reverbed[mid], noises[mid], db, event_times_sec=gt, seed=seed)
                for mode in MODES:
                    times, probs, _ = infer_audio(model, apply_frontend(mixed, mode, config))
                    events = decode_hysteresis(times, probs, .5)
                    score = match_events(gt, [e["time_sec"] for e in events], len(pcm) / RATE)
                    for key in counts[mode]:
                        counts[mode][key] += score[key]
            for mode, totals in counts.items():
                tp, fp, fn = totals["tp"], totals["fp"], totals["fn"]
                rows.append(dict(rt60_sec=seconds, snr_db=db, mode=mode, **totals,
                                 recall=tp / max(tp + fn, 1), fa_per_hour=fp * 3600 / duration,
                                 f1=2 * tp / max(2 * tp + fp + fn, 1)))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--synthetic-smoke", action="store_true")
    source.add_argument("--manifest", type=Path)
    source.add_argument("--auto-discover-local-matches", action="store_true")
    parser.add_argument("--drr", type=float, default=0.)
    backbone = Path("data/edge_phase1_artifacts/frame_mn10_mel.onnx")
    parser.add_argument("--backbone", type=Path, default=backbone if backbone.is_file() else Path("models/frame_mn10.onnx"))
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--rt60", nargs="+", type=float, default=[.3, .8, 1.4])
    parser.add_argument("--snr", nargs="+", type=float, default=[0., 5.])
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if not np.isfinite(args.snr).all():
        parser.error("SNR must be finite")
    model = session(args.backbone)
    noises, anchors = None, []
    if args.auto_discover_local_matches:
        tracks, noises, anchors = discover_matches(Path("比赛数据"), model)
    else:
        tracks = {"synthetic": synthetic_whistles()} if args.synthetic_smoke else load_tracks(args.manifest)
    rows = evaluate(tracks, model, args.rt60, args.snr, args.seed, args.synthetic_smoke, args.drr, noises)
    report = dict(source="比赛数据" if anchors else str(args.manifest or "synthetic"), seed=args.seed,
                  model=str(args.backbone), anchors=anchors, direct_to_reverb_db=args.drr,
                  onset=.5, offset=.25, tolerance_sec=.25, tracks=list(tracks),
                  duration_sec=sum(len(x) for x, _ in tracks.values()) / RATE, results=rows)
    lines = [f"# RIR ablation · DRR {args.drr:g} dB", "", "| RT60 (s) | SNR (dB) | Mode | Recall | FA/h | F1 |",
             "|---:|---:|---|---:|---:|---:|"]
    for row in rows:
        lines.append("| {rt60_sec} | {snr_db} | {mode} | {recall:.4f} | {fa_per_hour:.4f} | {f1:.4f} |".format(**row))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "ablation_report.json").write_text(json.dumps(report, indent=2, allow_nan=False), "utf8")
    (args.output_dir / "ablation_report.md").write_text("\n".join(lines) + "\n", "utf8")


if __name__ == "__main__":
    main()
