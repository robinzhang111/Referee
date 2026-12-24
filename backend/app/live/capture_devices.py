"""Discover FFmpeg capture inputs without requiring attached hardware."""

import platform
import re
from pathlib import Path

from app.media.ffmpeg_utils import MediaError, find_executable, start_media_process


def _device_command(executable: str, *args: str) -> str:
    try:
        command = [find_executable(executable), *args]
        with start_media_process(command) as process:
            stdout, stderr = process.communicate()
    except MediaError:
        return ""
    # DirectShow prints its inventory to stderr and exits with an error.
    return (stdout + stderr).decode("utf-8", errors="replace")


def supports_rkmpp() -> bool:
    encoders = _device_command("ffmpeg", "-hide_banner", "-encoders")
    return bool(re.search(r"^\s*V\S*\s+h264_rkmpp\s", encoders, re.MULTILINE))


def list_live_devices() -> dict:
    video_devices = []
    audio_devices = []
    system = platform.system()
    if system == "Windows":
        output = _device_command(
            "ffmpeg", "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"
        )
        device = None
        for line in output.splitlines():
            match = re.search(r'"(.+)"\s+\((video|audio)\)\s*$', line)
            if match:
                label, kind = match.groups()
                device = {"id": label, "label": label, "backend": "dshow"}
                (video_devices if kind == "video" else audio_devices).append(device)
            elif device is not None:
                alternative = re.search(r'Alternative name "(.+)"', line)
                if alternative:
                    device["id"] = alternative[1]
                device = None
    elif system == "Linux":
        for path in sorted(Path("/dev").glob("video[0-9]*")):
            video_devices.append({"id": str(path), "label": path.name, "backend": "v4l2"})
        for line in _device_command("arecord", "-l").splitlines():
            match = re.match(r"card (\d+): (.+), device (\d+): (.+)", line)
            if match:
                card, card_name, device, device_name = match.groups()
                audio_devices.append({
                    "id": f"hw:{card},{device}",
                    "label": f"{card_name} / {device_name}",
                    "backend": "alsa",
                })
    return {
        "video_devices": video_devices,
        "audio_devices": audio_devices,
        "supports_rkmpp": supports_rkmpp(),
    }
