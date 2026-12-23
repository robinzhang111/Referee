"""Fine-tune a YOLO checkpoint on match-disjoint basketball data and export best.onnx."""

import argparse
import os
from pathlib import Path

if __package__:
    from .dataset_split import build_dataset, split_arguments
    from .export_basketball_onnx import export_model, sidecar_arguments
else:
    from dataset_split import build_dataset, split_arguments
    from export_basketball_onnx import export_model, sidecar_arguments


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    split_arguments(parser)
    parser.add_argument("--weights", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--sample-image", required=True, type=Path, nargs="+")
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--patience", type=int, default=8)
    parser.add_argument("--size", type=int, default=640)
    parser.add_argument("--batch", type=int, default=16)
    parser.add_argument("--device", default="0")
    sidecar_arguments(parser)
    args = parser.parse_args(argv)
    try:
        if (min(args.epochs, args.patience, args.batch) <= 0 or args.size < 32 or args.size % 32
                or args.seed < 0):
            raise ValueError("Use positive training settings, nonnegative seed and a size divisible by 32")
        if not args.weights.is_file() or any(not image.is_file() for image in args.sample_image):
            raise ValueError("Local weights and validation sample images must exist")
        output = args.output_dir.resolve()
        output.mkdir(parents=True, exist_ok=False)
        os.environ.setdefault("YOLO_CONFIG_DIR", str(output / "ultralytics"))
        from ultralytics import YOLO
        from ultralytics import settings

        settings.update({"sync": False})
        data = build_dataset(args.manifest, output / "dataset", args.val_fraction, args.seed)
        detector = YOLO(str(args.weights), task="detect")
        if detector.task != "detect":
            raise ValueError("A YOLO detection checkpoint is required")
        detector.train(data=str(data), project=str(output), name="train", epochs=args.epochs,
                       patience=args.patience, imgsz=args.size, batch=args.batch, device=args.device,
                       seed=args.seed, deterministic=True, pretrained=True)
        best = Path(detector.trainer.best)
        if not best.is_file():
            raise RuntimeError("Training finished without a best.pt checkpoint")
        export_model(best, output, args.sample_image, size=args.size,
                     profile=args.profile, stem="best")
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
