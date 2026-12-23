"""Export fixed-shape YOLO with NMS or the official three-frame WASB HRNet."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace

if __package__:
    from .dataset_split import CLASSES
else:
    from dataset_split import CLASSES


def class_remap(names):
    names = [names[i] for i in range(4)] if isinstance(names, dict) and set(names) == set(range(4)) else names
    if not isinstance(names, (list, tuple)):
        raise ValueError("Expected four contiguous checkpoint class IDs")
    aliases = {"basketball": "ball", "basketball ball": "ball", "basketball rim": "rim"}
    order = [str(name).strip().casefold() for name in names]
    order = [aliases.get(name, name) for name in order]
    if len(order) != 4 or set(order) != set(CLASSES):
        raise ValueError(f"Checkpoint must contain precisely {CLASSES}; got {order}")
    return [CLASSES.index(name) for name in order]


def model_metadata(path, kind, width, height, *, profile="full"):
    with Path(path).open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    meta = dict(input_width=width, input_height=height)
    if kind == "wasb":
        return meta | dict(num_frames=3, heatmap_threshold=.5, sha256=digest)
    meta |= dict(output_format="xyxy_conf_cls", ball_class_ids=[0], player_class_ids=[1])
    if profile == "wo007":
        return meta
    meta |= dict(referee_class_ids=[2], rim_class_ids=[3])
    return meta if profile == "wo010" else meta | {"sha256": digest}


def check_parity(reference, observed, kind):
    import numpy as np

    if (reference.shape != observed.shape or reference.size == 0
            or not np.isfinite(reference).all() or not np.isfinite(observed).all()):
        raise ValueError("PyTorch and ORT must produce finite outputs of the same shape")
    if kind == "wasb":
        if (reference.ndim != 4 or reference.shape[:2] != (1, 3)
                or any(np.any((x < 0) | (x > 1)) for x in (reference, observed))):
            raise ValueError("WASB output must be [1,3,H,W] probabilities")
        error = float(np.max(np.abs(reference - observed)))
        if error > 1e-4:
            raise ValueError(f"WASB heatmap parity failed: {error:g}")
        return {"max_abs_error": error}
    if reference.ndim != 3 or reference.shape[0] != 1 or reference.shape[-1] != 6:
        raise ValueError("YOLO output must be [1,N,6]")
    expected, actual = (x[0, x[0, :, 4] > 0] for x in (reference, observed))
    if expected.shape != actual.shape or not np.array_equal(expected[:, 5], actual[:, 5]):
        raise ValueError("YOLO detection count or ordered class IDs differ")
    if (not np.isin(expected[:, 5], range(4)).all() or
            any(np.any(x[:, 2:4] < x[:, :2]) or np.any(x[:, 4] > 1) for x in (expected, actual))):
        raise ValueError("Invalid YOLO xyxy boxes, confidences or class IDs")
    box_error = float(np.max(np.abs(expected[:, :4] - actual[:, :4]), initial=0))
    conf_error = float(np.max(np.abs(expected[:, 4] - actual[:, 4]), initial=0))
    if box_error > .05 or conf_error > 1e-4:
        raise ValueError(f"YOLO parity failed: boxes={box_error:g}px, confidence={conf_error:g}")
    return {"detections": len(expected), "max_box_error_px": box_error, "max_conf_error": conf_error}


def _yolo_model(weights, confidence):
    import torch
    from ultralytics import YOLO
    from ultralytics.engine.exporter import NMSModel
    from ultralytics.nn.modules import Detect

    yolo = YOLO(str(weights), task="detect")
    model = yolo.model.cpu().float().eval()
    head = model.model[-1]
    if type(head) is not Detect or getattr(head, "end2end", False):
        raise ValueError("Expected a non-end-to-end YOLO11/YOLOv8 detection checkpoint")
    order = class_remap(model.names)
    head.export, head.format, head.dynamic, head.xyxy = True, "onnx", False, True
    nms = NMSModel(model, SimpleNamespace(format="onnx", dynamic=False, batch=1, max_det=300,
                                         conf=confidence, iou=.45, agnostic_nms=False, opset=17))

    class Detector(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.nms = nms
            self.register_buffer("class_ids", torch.tensor(order))

        def forward(self, images):
            rows = self.nms(images)
            classes = self.class_ids[rows[..., 5].long()].to(rows.dtype)
            classes = torch.where(rows[..., 4] > 0, classes, 0.)
            return torch.cat((rows[..., :5], classes.unsqueeze(-1)), dim=-1)

    return Detector().eval()


def _wasb_model(source, weights):
    import torch
    from omegaconf import OmegaConf

    source = Path(source) / "src"
    cfg = OmegaConf.load(source / "configs/model/wasb.yaml")
    if (cfg.frames_in, cfg.frames_out, cfg.rgb_diff, list(cfg.out_scales)) != (3, 3, False, [0]):
        raise ValueError("Expected upstream WASB three-frame, scale-zero RGB configuration")
    module_spec = importlib.util.spec_from_file_location("wasb_hrnet", source / "models/hrnet.py")
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    core = module.HRNet(cfg)
    saved = torch.load(weights, map_location="cpu", weights_only=True)
    core.load_state_dict(saved["model_state_dict"], strict=True)

    class Heatmaps(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.core = core
            self.register_buffer("mean", torch.tensor([.485, .456, .406] * 3).view(1, 9, 1, 1))
            self.register_buffer("std", torch.tensor([.229, .224, .225] * 3).view(1, 9, 1, 1))

        def forward(self, frames):
            return self.core((frames - self.mean) / self.std)[0].sigmoid()

    return Heatmaps().eval(), cfg.inp_width, cfg.inp_height


def _sample_tensor(images, width, height):
    import numpy as np
    from PIL import Image
    import torch

    tensors = []
    for path in images:
        with Image.open(path) as image:
            rgb = image.convert("RGB").resize((width, height), Image.Resampling.BILINEAR)
            tensors.append(np.asarray(rgb, dtype=np.float32).transpose(2, 0, 1) / 255)
    return torch.from_numpy(np.concatenate(tensors)[None])


def export_model(weights, output_dir, images, *, kind="yolo", size=640, confidence=.05,
                 wasb_source=None, profile="full", stem=None):
    import onnx
    import onnxruntime as ort
    import torch

    if not Path(weights).is_file():
        raise FileNotFoundError(f"Local weights required: {weights}")
    output_dir = Path(output_dir)
    stem = stem or ("wasb_ball" if kind == "wasb" else "possession_det")
    output = output_dir / f"{stem}.onnx"
    sidecar, audit = output.with_suffix(".meta.json"), output.with_suffix(".export.json")
    destinations = (output, sidecar, audit)
    if any(path.exists() for path in destinations):
        raise FileExistsError(f"Export files already exist for {output}")
    if kind == "wasb":
        if not wasb_source or len(images) != 3 or profile != "full":
            raise ValueError("WASB requires a source checkout and three chronological validation images")
        model, width, height = _wasb_model(wasb_source, weights)
        cases = [_sample_tensor(images, width, height)]
    else:
        if not images or size < 32 or size % 32 or not 0 < confidence < 1:
            raise ValueError("YOLO requires sample images, a positive multiple-of-32 size and 0 < confidence < 1")
        model, width, height = _yolo_model(weights, confidence), size, size
        cases = [_sample_tensor([image], width, height) for image in images]
    cases.append(torch.zeros_like(cases[0]))

    output_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output_dir) as directory, torch.no_grad():
        path = Path(directory) / output.name
        model(cases[0])  # Warm up Detect's fixed-size anchor cache.
        torch.onnx.export(model, (cases[0],), str(path), input_names=["images"],
                          output_names=["output"], opset_version=17, dynamo=False)
        onnx.checker.check_model(str(path))
        if kind == "yolo" and not any(node.op_type == "NonMaxSuppression" for node in onnx.load(path).graph.node):
            raise ValueError("Export lacks embedded ONNX NonMaxSuppression")
        session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        scores = [check_parity(model(case).numpy(),
                               session.run(["output"], {"images": case.numpy()})[0], kind)
                  for case in cases]
        if kind == "yolo" and not any(s["detections"] for s in scores[:-1]):
            raise ValueError("Validation images produced no detections. Supply a representative court image.")
        full = model_metadata(path, kind, width, height)
        encoded = model_metadata(path, kind, width, height, profile=profile)
        for target, data in ((sidecar, encoded), (audit, {"metadata": full, "parity": scores})):
            (Path(directory) / target.name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        published = []
        try:
            for target in destinations:
                with target.open("xb") as destination:
                    published.append(target)
                    with (Path(directory) / target.name).open("rb") as original:
                        shutil.copyfileobj(original, destination)
        except OSError:
            for target in published:
                target.unlink()
            raise
    print(output)
    return output


def sidecar_arguments(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--legacy-sidecar", dest="profile", action="store_const", const="wo007",
                       help="Emit the five fields accepted by WO-007")
    group.add_argument("--wo010-sidecar", dest="profile", action="store_const", const="wo010",
                       help="Keep all four class IDs and put SHA-256 in the export report")
    parser.set_defaults(profile="full")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", choices=("yolo", "wasb"), default="yolo")
    parser.add_argument("--weights", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--sample-image", required=True, nargs="+", type=Path)
    parser.add_argument("--size", default=640, type=int)
    parser.add_argument("--confidence", default=.05, type=float)
    parser.add_argument("--wasb-source", type=Path)
    sidecar_arguments(parser)
    args = parser.parse_args(argv)
    try:
        export_model(args.weights, args.output_dir, args.sample_image, kind=args.kind,
                     size=args.size, confidence=args.confidence, wasb_source=args.wasb_source,
                     profile=args.profile)
    except (ImportError, KeyError, OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
