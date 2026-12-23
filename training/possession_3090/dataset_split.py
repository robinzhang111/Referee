"""Build a YOLO detection dataset from a match_id,image_path,label_path CSV."""

import argparse
import csv
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import random
import shutil
from tempfile import TemporaryDirectory

CLASSES = ("ball", "player", "referee", "rim")
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


@dataclass(frozen=True)
class Sample:
    match_id: str
    image: Path
    label: Path


def read_manifest(manifest):
    manifest = Path(manifest).resolve()
    samples, owners = [], {}
    with manifest.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        fields = ("match_id", "image_path", "label_path")
        if not set(fields) <= set(rows.fieldnames or ()):
            raise ValueError("Manifest requires match_id, image_path, label_path")
        for index, row in enumerate(rows, 2):
            match, image, label = ((row.get(key) or "").strip() for key in fields)
            if not all((match, image, label)):
                raise ValueError(f"Manifest line {index}: empty field")
            image, label = (manifest.parent / image).resolve(), (manifest.parent / label).resolve()
            if image.suffix.lower() not in IMAGE_SUFFIXES or not image.is_file() or not label.is_file():
                raise ValueError(f"Manifest line {index}: missing or unsupported image/label")
            with image.open("rb") as source:
                fingerprint = hashlib.file_digest(source, "sha256").hexdigest()
            if fingerprint in owners:
                raise ValueError(f"Duplicate image on line {index} (first seen on line {owners[fingerprint]})")
            owners[fingerprint] = index
            for line_no, line in enumerate(label.read_text(encoding="utf-8-sig").splitlines(), 1):
                fields_in_line = line.split()
                if not fields_in_line:
                    continue
                try:
                    cls, *box = fields_in_line
                    x, y, w, h = map(float, box)
                    if (cls not in {"0", "1", "2", "3"} or
                            not all(math.isfinite(v) and 0 <= v <= 1 for v in (x, y, w, h))
                            or not w or not h):
                        raise ValueError
                except ValueError as exc:
                    raise ValueError(f"{label}:{line_no}: expected YOLO class 0–3 and normalized xywh") from exc
            samples.append(Sample(match, image, label))
    return samples


def split_matches(samples, val_fraction=.25, seed=42):
    ids = sorted({sample.match_id for sample in samples})
    if len(ids) < 2 or not 0 < val_fraction < 1:
        raise ValueError("Need at least two matches and a validation fraction between zero and one")
    random.Random(seed).shuffle(ids)
    val = set(ids[:max(1, min(len(ids) - 1, round(len(ids) * val_fraction)))])
    return {"train": [s for s in samples if s.match_id not in val],
            "val": [s for s in samples if s.match_id in val]}


def build_dataset(manifest, output_dir, val_fraction=.25, seed=42):
    output = Path(output_dir).resolve()
    if output.exists():
        raise FileExistsError(f"Use a new dataset directory: {output}")
    splits = split_matches(read_manifest(manifest), val_fraction, seed)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as directory:
        staging = Path(directory) / "dataset"
        audit = {}
        for split, samples in splits.items():
            images, labels = staging / "images" / split, staging / "labels" / split
            images.mkdir(parents=True)
            labels.mkdir(parents=True)
            audit[split] = []
            for i, sample in enumerate(samples):
                name = f"{i:07d}{sample.image.suffix.lower()}"
                shutil.copyfile(sample.image, images / name)
                (labels / Path(name).with_suffix(".txt")).write_text(
                    sample.label.read_text(encoding="utf-8-sig"), encoding="utf-8", newline="\n")
                audit[split].append({"image": name, "match_id": sample.match_id})
        # JSON scalars are valid YAML and quote Windows paths safely.
        (staging / "data.yaml").write_text(
            f"path: {json.dumps(output.as_posix(), ensure_ascii=False)}\ntrain: images/train\n"
            "val: images/val\nnc: 4\nnames:\n"
            + "".join(f"  {i}: {name}\n" for i, name in enumerate(CLASSES)), encoding="utf-8")
        (staging / "split.json").write_text(json.dumps({"seed": seed, "splits": audit}, indent=2),
                                             encoding="utf-8")
        if output.exists():
            raise FileExistsError(f"Dataset directory already exists: {output}")
        staging.rename(output)
    return output / "data.yaml"


def split_arguments(parser):
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--val-fraction", type=float, default=.25)
    parser.add_argument("--seed", type=int, default=42)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    split_arguments(parser)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        print(build_dataset(args.manifest, args.output_dir, args.val_fraction, args.seed))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
