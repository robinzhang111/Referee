"""Executable lookup and shell-free, hidden-window process execution."""

import shutil
import subprocess
from collections.abc import Sequence


class MediaError(RuntimeError):
    """A media tool is unavailable or could not process its input."""


def find_executable(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise MediaError(f"{name} was not found on PATH")
    return path


def start_media_process(command: Sequence[str], *, stderr=subprocess.PIPE) -> subprocess.Popen:
    try:
        return subprocess.Popen(
            list(command), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=stderr, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as exc:
        raise MediaError(f"Cannot start {command[0]}: {exc}") from exc


def run_media_command(command: Sequence[str]) -> bytes:
    with start_media_process(command) as process:
        stdout, stderr = process.communicate()
    if process.returncode:
        detail = stderr.decode("utf-8", errors="replace").strip()
        raise MediaError(f"{command[0]} exited with {process.returncode}: {detail}")
    return stdout
