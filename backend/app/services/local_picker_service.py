"""Native OS file picker for local desktop sessions."""

from __future__ import annotations

import os
import subprocess
import sys

LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}

WINDOWS_FILTERS = {
    "video": "视频文件 (*.mp4;*.mov;*.mkv;*.avi;*.ts;*.m4v;*.webm)|*.mp4;*.mov;*.mkv;*.avi;*.ts;*.m4v;*.webm|所有文件 (*.*)|*.*",
    "audio": "音频文件 (*.wav;*.mp3;*.m4a;*.aac;*.flac)|*.wav;*.mp3;*.m4a;*.aac;*.flac|所有文件 (*.*)|*.*",
    "scoresheet": "图片文件 (*.png;*.jpg;*.jpeg;*.webp)|*.png;*.jpg;*.jpeg;*.webp|所有文件 (*.*)|*.*",
    "any": "所有文件 (*.*)|*.*",
}

DIALOG_TITLES = {
    "video": "选择本机比赛视频（免复制直连）",
    "audio": "选择本机比赛音频",
    "scoresheet": "选择本机记录表图片",
    "any": "选择本机文件",
}


def is_loopback_host(host: str | None) -> bool:
    return (host or "").strip().lower() in LOOPBACK_HOSTS


def _open_native_file_dialog(media_type: str = "video") -> str | None:
    kind = media_type if media_type in WINDOWS_FILTERS else "any"
    title = DIALOG_TITLES[kind]
    if os.name == "nt":
        file_filter = WINDOWS_FILTERS[kind]
        script = (
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$owner = New-Object System.Windows.Forms.Form; "
            "$owner.TopMost = $true; $owner.StartPosition = 'Manual'; "
            "$owner.Location = New-Object System.Drawing.Point(-32000, -32000); "
            "$owner.Size = New-Object System.Drawing.Size(1, 1); "
            "$dlg = New-Object System.Windows.Forms.OpenFileDialog; "
            f"$dlg.Title = '{title}'; "
            f"$dlg.Filter = '{file_filter}'; "
            "$dlg.Multiselect = $false; "
            "$dlg.RestoreDirectory = $true; "
            "try { "
            "  if ($dlg.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK) { "
            "    [Console]::Out.Write($dlg.FileName) "
            "  } "
            "} finally { $owner.Dispose() }"
        )
        completed = subprocess.run(
            ["powershell.exe", "-NoProfile", "-STA", "-Command", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if completed.returncode != 0:
            raise RuntimeError(completed.stderr.strip() or "无法打开 Windows 文件选择框")
        selected = completed.stdout.strip()
        return selected or None

    # Non-Windows fallback using tkinter if available.
    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception as exc:
        raise RuntimeError(f"当前系统({sys.platform})不支持本地文件选择框") from exc
    root = tk.Tk()
    root.withdraw()
    try:
        selected = filedialog.askopenfilename(title=title)
        return selected or None
    finally:
        root.destroy()


def pick_local_file(media_type: str = "video") -> dict[str, object]:
    selected = _open_native_file_dialog(media_type)
    return {"cancelled": selected is None, "path": selected}
