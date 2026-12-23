"""Best-effort disk cache for pre-threshold ONNX whistle scores."""

import hashlib
import json
import os
from pathlib import Path
import tempfile
from zipfile import BadZipFile
from zlib import error as ZlibError

from .onnx_audio import numpy_module


PROJECT_ROOT = Path(__file__).resolve().parents[3]
SAMPLE_BYTES = 64 * 1024


def cache_path(media_path, **inference):
    if os.environ.get("REFEREE_DISABLE_WHISTLE_CACHE") == "1":
        return None
    try:
        with Path(media_path).open("rb") as stream:
            stat = os.fstat(stream.fileno())
            sample = hashlib.sha256(stream.read(SAMPLE_BYTES))
            stream.seek(max(0, stat.st_size - SAMPLE_BYTES))
            sample.update(stream.read(SAMPLE_BYTES))
            updated = os.fstat(stream.fileno())
        if (stat.st_size, stat.st_mtime_ns) != (updated.st_size, updated.st_mtime_ns):
            return None
    except OSError:
        return None
    payload = json.dumps((1, stat.st_size, stat.st_mtime_ns, sample.hexdigest(), inference),
                         sort_keys=True, separators=(",", ":"), allow_nan=False)
    key = hashlib.sha256(payload.encode()).hexdigest()
    data_dir = Path(os.environ.get("DATA_DIR") or PROJECT_ROOT / "data")
    directory = Path(os.environ.get("REFEREE_WHISTLE_CACHE_DIR") or data_dir / "cache" / "whistle")
    return directory / f"{key}.npz"


def load_curve(path, duration):
    if path is None:
        return None
    try:
        if not path.is_file():
            return None
        np = numpy_module()
        with np.load(path, allow_pickle=False) as archive:
            times = archive["times_sec"]
            probs = archive["probs"]
            stored_duration, step = archive["duration_sec"].item(), archive["sample_step_sec"].item()
        if (stored_duration != duration or not np.isfinite(step) or step <= 0
                or times.dtype != np.float64 or probs.dtype != np.float64
                or times.ndim != 1 or times.shape != probs.shape
                or not np.isfinite(times).all() or np.any(np.diff(times) <= 0)
                or (times.size and (times[0] < 0 or times[-1] > duration))
                or not np.all((probs >= 0) & (probs <= 1))):
            return None
        return times, probs, step
    except (OSError, ValueError, TypeError, KeyError, EOFError, BadZipFile, ZlibError):
        return None


def save_curve(path, times, probs, duration, step):
    if path is None:
        return
    temporary = None
    try:
        np = numpy_module()
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            np.savez_compressed(stream, times_sec=np.asarray(times, dtype=np.float64),
                                probs=np.asarray(probs, dtype=np.float64),
                                duration_sec=duration, sample_step_sec=step)
        os.replace(temporary, path)
    except OSError:
        pass
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


NARROWBAND_KEYS = ("frame_starts", "frame_ends", "rms", "ratio", "snr", "tonality", "peak_freq")


def load_narrowband_features(path, duration):
    if path is None:
        return None
    try:
        if not path.is_file():
            return None
        np = numpy_module()
        with np.load(path, allow_pickle=False) as archive:
            stored_duration = archive["duration_sec"].item()
            arrays = [archive[key] for key in NARROWBAND_KEYS]
        if stored_duration != duration:
            return None
        size = arrays[0].shape[0] if arrays[0].ndim == 1 else -1
        if size < 0 or any(arr.ndim != 1 or arr.shape != (size,) or arr.dtype != np.float64 for arr in arrays):
            return None
        if any(not np.isfinite(arr).all() for arr in arrays):
            return None
        return tuple(arr.tolist() for arr in arrays)
    except (ImportError, OSError, ValueError, TypeError, KeyError, EOFError, BadZipFile, ZlibError):
        return None


def save_narrowband_features(path, features, duration):
    if path is None:
        return
    temporary = None
    try:
        np = numpy_module()
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {key: np.asarray(values, dtype=np.float64)
                   for key, values in zip(NARROWBAND_KEYS, features)}
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            np.savez_compressed(stream, duration_sec=duration, **payload)
        os.replace(temporary, path)
    except (ImportError, OSError):
        pass
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
