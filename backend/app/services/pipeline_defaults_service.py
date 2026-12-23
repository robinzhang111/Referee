import os
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from fastapi import HTTPException

from app.detectors import default_registry
from app.media import write_stream_atomic
from app.schemas.analysis import DetectorInfoOut
from app.schemas.system import PipelineDefaults


MODELS = {
    "whistle": (("hybrid_whistle", "frame_mn10.onnx"),
                ("onnx_frame_mn10", "frame_mn10.onnx"),
                ("onnx_ced_tiny", "ced_tiny.onnx")),
    "possession": (("onnx_possession_start", "possession_det.onnx"),),
    "reporting_end": (("onnx_reporting_end", "referee_pose.onnx"),),
}
FALLBACK = {"whistle": "baseline_narrowband", "possession": "video_motion_start",
            "reporting_end": "video_reporting_end"}
WEIGHT_FILES = tuple(dict.fromkeys(file for candidates in MODELS.values() for _, file in candidates)) + ("wasb_ball.onnx",)
FALLBACK_END_INFO = DetectorInfoOut(name="fallback_end_window", version="1.0.0", kind="reporting_end",
                                   description="固定后滚终点", default_params={"post_roll_sec": 8.0})


def reporting_end_infos():
    try:
        return default_registry.list("reporting_end") or [FALLBACK_END_INFO]
    except (KeyError, ValueError):
        return [FALLBACK_END_INFO]


def weight_status():
    directory = Path(os.environ.get("REFEREE_MODELS_DIR") or
                     Path(__file__).resolve().parents[3] / "models")
    return {file: (directory / file).is_file() for file in WEIGHT_FILES}


def resolve_detector(name, kind, weights):
    if name == "auto":
        available = {info.name for info in (reporting_end_infos() if kind == "reporting_end"
                                            else default_registry.list(kind))}
        name = next((candidate for candidate, file in MODELS[kind]
                     if candidate in available and weights[file]), FALLBACK[kind])
        if kind == "possession" and name not in available:
            name = "fallback_window"
        if kind == "reporting_end" and name not in available:
            name = "fallback_end_window"
    try:
        return default_registry.get(name, kind)
    except KeyError as error:
        if kind == "reporting_end" and name == FALLBACK_END_INFO.name:
            # The service can apply the fixed window if the old registry lacks this category.
            return SimpleNamespace(info=FALLBACK_END_INFO, detect=lambda *_: None)
        raise HTTPException(422, "检测器不存在或种类不匹配") from error


def load_defaults(settings):
    defaults = {"pre_roll_sec": settings.default_pre_roll_sec, "post_roll_sec": settings.default_post_roll_sec}
    try:
        saved = PipelineDefaults.model_validate_json((settings.data_dir / "pipeline_defaults.json").read_bytes())
        result = PipelineDefaults(**(defaults | saved.model_dump(exclude_unset=True)))
        validate_vlm_fields(result)
        return result
    except FileNotFoundError:
        return PipelineDefaults(**defaults)
    except (OSError, ValueError) as error:
        raise HTTPException(500, "无法读取流水线默认配置") from error


def vlm_options(defaults):
    return {"base_url": defaults.vlm_base_url.strip() or os.environ.get("VLM_BASE_URL", "").strip(),
            "model": defaults.vlm_model.strip() or os.environ.get("VLM_MODEL", "").strip()}


def vlm_configured(defaults):
    return bool(os.environ.get("VLM_API_KEY", "").strip() and all(vlm_options(defaults).values()))


def validate_vlm_fields(defaults):
    key = os.environ.get("VLM_API_KEY", "").strip()
    if key and (key in defaults.vlm_base_url or key in defaults.vlm_model):
        raise ValueError("VLM 凭据只能通过环境变量传入")
    if defaults.vlm_base_url:
        url = urlsplit(defaults.vlm_base_url.strip())
        if (url.scheme not in ("http", "https") or not url.hostname or url.username is not None
                or url.password is not None or url.query or url.fragment):
            raise ValueError("VLM 地址必须为不带凭据、查询参数或片段的 HTTP(S) 地址")


def defaults_output(defaults):
    weights = weight_status()
    return {**defaults.model_dump(), "resolved": {
        "whistle_detector": resolve_detector(defaults.whistle_detector, "whistle", weights).info.name,
        "possession_detector": resolve_detector(defaults.possession_detector, "possession", weights).info.name,
        "reporting_end_detector": resolve_detector(defaults.reporting_end_detector, "reporting_end", weights).info.name,
        "weights": weights,
        "vlm_configured": vlm_configured(defaults),
    }}


def save_defaults(settings, defaults):
    try:
        validate_vlm_fields(defaults)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    result = defaults_output(defaults)
    try:
        write_stream_atomic([defaults.model_dump_json().encode("utf-8")],
                            settings.data_dir / "pipeline_defaults.json")
    except OSError as error:
        raise HTTPException(500, "无法写入流水线默认配置") from error
    return result
