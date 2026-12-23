"""Package the two lab training kits or validate and install returned ONNX models."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
KIT_FILES = {
    "whistle_3090": ("dataset.py", "export_onnx.py", "finetune.py", "manifest_example.csv",
                     "run_export_pretrained.sh", "run_finetune.sh"),
    "possession_3090": ("dataset_split.py", "export_basketball_onnx.py", "finetune_basketball.py",
                        "run_export_vision.sh", "run_finetune_vision.sh"),
}
COMMON = (".gitattributes", "README.md", "requirements-3090.txt")
DETECTORS = {
    "frame_mn10": "onnx_frame_mn10", "ced_tiny": "onnx_ced_tiny",
    "possession_det": "onnx_possession_start", "wasb_ball": "onnx_possession_start (WASB)",
}


def pack_training(output, root=ROOT):
    output = Path(output).resolve()
    paths = [root / "training" / kit / name for kit, files in KIT_FILES.items()
             for name in COMMON + files]
    if output.suffix.lower() != ".zip":
        raise ValueError("--output must be a .zip file")
    if output.is_relative_to(root.resolve() / "training"):
        raise ValueError("Write the bundle outside the training source directory")
    with tempfile.TemporaryDirectory(dir=output.parent) as scratch:
        archive = Path(scratch) / "training.zip"
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as bundle:
            for path in paths:
                if path.is_symlink() or path.resolve() != path:
                    raise ValueError(f"Training source must not be a symlink: {path}")
                data = path.read_bytes()
                if path.suffix == ".sh" and (b"\r" in data or not data.startswith(b"#!") or
                                             not data.endswith(b"\n")):
                    raise ValueError(f"Expected pure LF Bash without BOM: {path.name}")
                bundle.writestr(path.relative_to(root).as_posix(), data)
        archive.replace(output)
    return paths


def _validate_models(source, staging):
    import onnxruntime as ort

    paths = sorted((p for p in source.iterdir() if p.suffix.lower() == ".onnx"),
                   key=lambda p: p.name.casefold())
    if not paths:
        raise ValueError(f"No ONNX files found: {source}")
    names = {path.name.casefold() for path in paths}
    if len(names) != len(paths):
        raise ValueError("Duplicate model filenames under case-insensitive comparison")
    for orphan in source.glob("*.meta.json"):
        if (not orphan.name.endswith(".training.meta.json")
                and orphan.name[:-len(".meta.json")].casefold() + ".onnx" not in names):
            raise ValueError(f"Missing ONNX for {orphan.name}")
    rows = []
    for path in paths:
        meta_path = path.with_suffix(".meta.json")
        if not path.is_file() or not meta_path.is_file() or path.is_symlink() or meta_path.is_symlink():
            raise ValueError(f"Expected regular files {path.name} and {meta_path.name}")
        meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
        if not isinstance(meta, dict):
            raise ValueError(f"{meta_path.name}: expected a JSON object")
        payload = path.read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        if "sha256" in meta and (
            not isinstance(meta["sha256"], str)
            or not re.fullmatch(r"[a-fA-F0-9]{64}", meta["sha256"])
            or meta["sha256"].lower() != digest
        ):
            raise ValueError(f"SHA-256 mismatch or invalid digest: {path.name}")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        try:
            # Loading bytes also requires the graph to be self-contained.
            ort.InferenceSession(payload, sess_options=options, providers=["CPUExecutionProvider"])
        except Exception as exc:
            raise ValueError(f"ONNX Runtime could not load {path.name}: {exc}") from exc
        installed = dict(meta)
        if path.stem in ("frame_mn10", "ced_tiny") and "sha256" in installed:
            installed["sha256"] = digest
        if path.stem == "possession_det":
            # WO-010 calculates its own hash and rejects unknown sidecar fields.
            installed.pop("sha256", None)
        (staging / path.name).write_bytes(payload)
        (staging / meta_path.name).write_text(
            json.dumps(installed, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
        rows.append({"file": path.name, "detector": DETECTORS.get(path.stem, "unregistered"),
                     "sha256": digest, "verified": "sha256" in meta,
                     "target_class_indices": meta.get("target_class_indices")})
    return rows


def install_models(source, target, *, dry_run=False):
    source, target = Path(source).resolve(), Path(target).absolute()
    if not source.is_dir():
        raise ValueError(f"Model source is not a directory: {source}")
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise ValueError(f"Model destination must be a regular directory: {target}")
    target = target.resolve()
    if source.is_relative_to(target) or target.is_relative_to(source):
        raise ValueError("Source and destination must be separate directory trees")
    with tempfile.TemporaryDirectory(prefix="referee-model-validation-") as scratch:
        validated = Path(scratch)
        rows = _validate_models(source, validated)
        if dry_run:
            return rows
        target.parent.mkdir(parents=True, exist_ok=True)
        lock = target.with_name(f".{target.name}.install-lock")
        lock.mkdir()
        previous = lock / "previous"
        try:
            prepared = lock / "prepared"
            if target.exists():
                shutil.copytree(target, prepared, symlinks=True)
            else:
                prepared.mkdir()
            for path in validated.iterdir():
                # Replace the staged pathname, without writing through existing links.
                dest = prepared / path.name
                if dest.is_symlink() or dest.is_file():
                    dest.unlink()
                shutil.copyfile(path, dest)
            if target.exists():
                target.rename(previous)
            try:
                prepared.rename(target)
            except BaseException:
                if previous.exists():
                    previous.rename(target)
                raise
            if previous.exists():
                shutil.rmtree(previous)
        finally:
            if not previous.exists():
                shutil.rmtree(lock)
            else:
                print(f"Previous models preserved for recovery: {previous}")
        return rows


def _summary(rows, target, dry_run):
    print("Validated (dry-run)" if dry_run else "Installed")
    print(f"Models directory: {target}")
    print(f"{'Model':24} {'Detector':32} {'SHA-256'}")
    for row in rows:
        print(f"{row['file']:24} {row['detector']:32} "
              f"{row['sha256']} ({'verified' if row['verified'] else 'computed'})")
    stems = {Path(row["file"]).stem: row for row in rows}
    whistles = [DETECTORS[stem] for stem in ("frame_mn10", "ced_tiny") if stem in stems]
    if whistles:
        print("python scripts/benchmark_whistle.py --media game.mp4 --ground-truth whistles.csv "
              "--detectors baseline_narrowband " + " ".join(whistles))
        overrides = {DETECTORS[stem]: {"target_class_indices": stems[stem]["target_class_indices"]}
                     for stem in ("frame_mn10", "ced_tiny") if stem in stems
                     and stems[stem]["target_class_indices"] not in (None, [396])}
        if overrides:
            print("Pass this JSON via --params-json:", json.dumps(overrides))
    if {"possession_det", "wasb_ball"} & stems.keys():
        print("python scripts/benchmark_possession.py --media game.mp4 --ground-truth starts.csv "
              "--detectors fallback_window video_motion_start onnx_possession_start")
        if "possession_det" not in stems:
            print("WASB also needs a primary possession_det.onnx.")
    print("For a custom models directory, set REFEREE_MODELS_DIR to that path before benchmarking.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    pack = commands.add_parser("pack-training")
    pack.add_argument("--output", type=Path, required=True)
    install = commands.add_parser("install-models")
    install.add_argument("--from-dir", type=Path, required=True)
    install.add_argument("--models-dir", type=Path, default=ROOT / "models")
    install.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "pack-training":
            files = pack_training(args.output)
            print(f"Packed {len(files)} training sources: {args.output}")
        else:
            _summary(install_models(args.from_dir, args.models_dir, dry_run=args.dry_run),
                     args.models_dir, args.dry_run)
    except ImportError:
        parser.error('ONNX Runtime required. Install the backend onnx extra: python -m pip install "./backend[onnx]"')
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
