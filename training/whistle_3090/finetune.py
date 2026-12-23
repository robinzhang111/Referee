"""Fine-tune a one-logit whistle classifier and export its best checkpoint."""

import argparse
from collections import Counter
import math
from pathlib import Path
import random
import sys
from tempfile import TemporaryDirectory
from time import monotonic

import numpy as np

if __package__:
    from .dataset import decode_recordings, make_windows, read_manifest, split_recordings, window_targets
    from .export_onnx import (build_model, export_model, model_arguments, read_audioset_labels,
                              sha256, waveform_samples, write_json)
else:
    from dataset import decode_recordings, make_windows, read_manifest, split_recordings, window_targets
    from export_onnx import (build_model, export_model, model_arguments, read_audioset_labels,
                             sha256, waveform_samples, write_json)


def binary_metrics(labels, probabilities, threshold=.5):
    """F1 at a fixed threshold, AP from the precision at each distinct score."""
    truth, scores = np.asarray(labels).ravel(), np.asarray(probabilities).ravel()
    if (truth.size == 0 or truth.shape != scores.shape or not np.isin(truth, [0, 1]).all()
            or not np.isfinite(scores).all() or not ((0 <= scores) & (scores <= 1)).all()
            or not 0 <= threshold <= 1):
        raise ValueError("Expected nonempty binary labels and probabilities in [0, 1]")
    predicted = scores >= threshold
    tp = int(np.count_nonzero(predicted & (truth == 1)))
    fp = int(np.count_nonzero(predicted & (truth == 0)))
    positives = int(truth.sum())
    fn = positives - tp
    order = np.argsort(-scores, kind="stable")
    ranked = scores[order]
    cutoffs = np.flatnonzero(np.r_[ranked[:-1] != ranked[1:], True])
    hits = np.cumsum(truth[order])[cutoffs]
    ap = float(np.dot(np.diff(hits, prepend=0), hits / (cutoffs + 1)) / positives) if positives else 0.
    return {"precision": tp / (tp + fp) if tp + fp else 0.,
            "recall": tp / positives if positives else 0.,
            "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.,
            "ap": ap, "tp": tp, "fp": fp, "fn": fn}


def prepare_split(args, recordings, audio):
    sample_rate = 16000
    size = waveform_samples(args.model)
    window_sec = size / sample_rate
    # Frame logits follow the upstream 40-ms grid. CED gives one score per 2-s window.
    frames = 250 if args.model == "frame_mn10" else None
    hop = args.hop_sec if args.hop_sec is not None else (5.0 if frames else .5)
    train, val = split_recordings(recordings, {path: len(samples) for path, samples in audio.items()},
                                  val_fraction=args.val_fraction, seed=args.seed,
                                  allow_single_match_split=args.allow_single_match_split)
    train_windows = make_windows(train, sample_rate, window_sec, hop, training=True, seed=args.seed,
                                 random_negatives_per_positive=args.negative_ratio)
    val_windows = make_windows(val, sample_rate, window_sec, hop)
    split = {}
    for name, windows in (("train", train_windows), ("val", val_windows)):
        if not windows:
            raise ValueError(f"{name} contains no windows")
        y, mask = (np.stack(values) for values in zip(
            *(window_targets(w, sample_rate, frame_count=frames) for w in windows)))
        positives, valid = int(y[mask].sum()), int(mask.sum())
        if not 0 < positives < valid:
            raise ValueError(f"{name} must contain both labels. Check annotations or choose another split seed.")
        split[name] = (windows, y, mask)
    return size, split


def train_model(args, recordings, audio):
    import torch
    from torch.nn import functional as F

    if args.device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA is unavailable. Check the RTX 3090 driver and PyTorch CUDA build.")
    random.seed(args.seed)
    torch.manual_seed(args.seed)
    device = torch.device(args.device)
    size, split = prepare_split(args, recordings, audio)
    labels = read_audioset_labels(args.audioset_labels)
    model, head, top, _, _ = build_model(args.model, args.source, args.weights, labels, binary=True)
    model.to(device)
    for p in model.parameters():
        p.requires_grad_(args.unfreeze == "all")
    head.requires_grad_(True)
    if args.unfreeze == "top":
        top.requires_grad_(True)
    optimizer = torch.optim.AdamW((p for p in model.parameters() if p.requires_grad), lr=args.lr)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs)
    _, y_train, mask_train = split["train"]
    pos = float(y_train[mask_train].sum())
    weight = torch.tensor((int(mask_train.sum()) - pos) / pos, device=device, dtype=torch.float32)
    bce = torch.nn.BCEWithLogitsLoss(pos_weight=weight, reduction="none")

    def batches(which, shuffle):
        windows, y, mask = split[which]
        order = np.arange(len(windows))
        if shuffle:
            generator.shuffle(order)
        for start in range(0, len(order), args.batch_size):
            indices = order[start:start + args.batch_size]
            waveforms = np.zeros((len(indices), size), dtype=np.float32)
            for row, index in enumerate(indices):
                window = windows[index]
                waveforms[row, :window.stop - window.start] = audio[window.recording.path][window.start:window.stop]
            yield (torch.from_numpy(waveforms).to(device),
                   torch.from_numpy(y[indices]).to(device), torch.from_numpy(mask[indices]).to(device))

    generator = np.random.default_rng(args.seed)
    val_sample = next(batches("val", False))[0][0].cpu().numpy()
    output = args.output_dir
    output.mkdir(parents=True, exist_ok=False)
    checkpoint = output / "best.pt"
    participants = {key: sorted({window.recording.match_id for window in value[0]})
                    for key, value in split.items()}
    provenance = {
        "trained_matches_count": len(participants["train"]),
        "train_matches": participants["train"], "val_matches": participants["val"],
        "single_match_split": participants["train"] == participants["val"],
        "seed": args.seed, "manifest_sha256": sha256(args.manifest),
        "upstream_weights_sha256": sha256(args.weights),
        "loss": args.loss, "unfreeze": args.unfreeze, "lr": args.lr, "pos_weight": float(weight),
        "windows": {key: dict(Counter(w.kind for w in value[0])) for key, value in split.items()},
    }
    best_key, history, stale = (-1., -1.), [], 0
    started = monotonic()
    for epoch in range(1, args.epochs + 1):
        if args.unfreeze == "all":
            model.train()
        else:
            model.eval()  # Keep frozen BatchNorm state and upstream augmentation fixed.
        epoch_losses = []
        for waveform, truth, valid in batches("train", True):
            optimizer.zero_grad(set_to_none=True)
            logits = model(waveform).squeeze(-1)
            logits, target = logits[valid], truth[valid]
            losses = bce(logits, target)
            if args.loss == "focal":
                probability_correct = torch.exp(-F.binary_cross_entropy_with_logits(logits, target, reduction="none"))
                losses = losses * (1 - probability_correct).square()
            loss = losses.mean()
            if not torch.isfinite(loss):
                raise RuntimeError("Training loss is not finite")
            loss.backward()
            optimizer.step()
            epoch_losses.append(float(loss.detach()))
            if monotonic() - started >= args.max_train_sec:
                break
        scheduler.step()
        model.eval()
        scores, targets = [], []
        with torch.inference_mode():
            for waveform, truth, valid in batches("val", False):
                logits = model(waveform).squeeze(-1)
                scores.append(logits[valid].sigmoid().cpu().numpy())
                targets.append(truth[valid].cpu().numpy())
        metrics = binary_metrics(np.concatenate(targets), np.concatenate(scores))
        history.append({"epoch": epoch, "train_steps": len(epoch_losses),
                        "train_loss": sum(epoch_losses) / len(epoch_losses)} | metrics)
        print(history[-1], flush=True)
        key = (metrics["f1"], metrics["ap"]) if args.select_by == "f1" else (metrics["ap"], metrics["f1"])
        if key > best_key:
            best_key, stale = key, 0
            best = provenance | {"epoch": epoch, "val_f1": metrics["f1"], "val_ap": metrics["ap"],
                                 "select_by": args.select_by}
            torch.save({"model_name": args.model, "state_dict": model.state_dict(),
                        "provenance": best}, checkpoint)
        else:
            stale += 1
        if stale >= args.patience or monotonic() - started >= args.max_train_sec:
            break
    write_json(output / "metrics.json", best | {"history": history,
               "train_and_validation_elapsed_sec": monotonic() - started})
    saved = torch.load(checkpoint, map_location="cpu", weights_only=True)
    model.load_state_dict(saved["state_dict"])
    export_model(model, args.model, output, binary=True, example=val_sample,
                 provenance=best | {"checkpoint_sha256": sha256(checkpoint)})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    model_arguments(parser)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--allow-single-match-split", action="store_true")
    parser.add_argument("--val-fraction", type=float, default=.25)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--hop-sec", type=float)
    parser.add_argument("--negative-ratio", type=float, default=2.)
    parser.add_argument("--unfreeze", choices=("head", "top", "all"), default="head")
    parser.add_argument("--loss", choices=("bce", "focal"), default="bce")
    parser.add_argument("--select-by", choices=("f1", "ap"), default="f1")
    parser.add_argument("--epochs", type=int, default=8)
    parser.add_argument("--patience", type=int, default=3)
    parser.add_argument("--lr", type=float, default=3e-4)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--max-train-sec", type=float, default=600.)
    parser.add_argument("--device", choices=("cuda", "cpu"), default="cuda")
    args = parser.parse_args(argv)
    if args.weights is None:
        parser.error("--weights is required")
    for value in (args.epochs, args.batch_size, args.patience, args.max_train_sec, args.lr):
        if not math.isfinite(value) or value <= 0:
            parser.error("Epochs, batch size, patience, training time and learning rate must be positive")
    if not math.isfinite(args.negative_ratio) or args.negative_ratio < 0:
        parser.error("--negative-ratio must be nonnegative and finite")
    if args.output_dir.exists():
        parser.error("--output-dir must be a new directory")
    try:
        recordings = read_manifest(args.manifest)
        if len({r.match_id for r in recordings}) < 2 and not (args.allow_single_match_split and len(recordings) == 1):
            raise ValueError("Need two matches or one recording with --allow-single-match-split")
        with TemporaryDirectory(prefix="whistle-pcm-") as cache:
            audio = decode_recordings(recordings, cache, 16000)
            try:
                train_model(args, recordings, audio)
            finally:
                audio.clear()
    except (ImportError, OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
