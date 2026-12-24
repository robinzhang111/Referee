#!/usr/bin/env bash
set -euo pipefail

fail() { printf '%s\n' "$*" >&2; exit 1; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }

case "${1:-}" in
    --help|-h) printf 'Usage: PORT=8000 bash %s [--install-systemd]\n' "$0"; exit 0 ;;
    --install-systemd) [[ $# == 1 ]] || fail "Use --help for usage." ;;
    '') [[ $# == 0 ]] || fail "Use --help for usage." ;;
    *) fail "Use --help for usage." ;;
esac

case "$(uname -s):$(uname -m)" in
    Linux:aarch64|Linux:arm64) ;;
    *) fail "This installer requires ARM64 Linux." ;;
esac
(( EUID != 0 )) || fail "Run as the desktop user. The installer calls sudo when needed."

repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)"
port="${PORT:-8000}"
[[ "$port" =~ ^[1-9][0-9]{0,4}$ ]] && (( port <= 65535 )) ||
    fail "PORT must be an integer from 1 to 65535."

command -v python3 >/dev/null &&
    python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' ||
    fail "Install Python 3.11+ and the matching venv package."

rockchip_url=https://github.com/nyanmisaka/ffmpeg-rockchip
if ! encoders="$(ffmpeg -hide_banner -encoders)"; then
    fail "Install a board-compatible FFmpeg and ffprobe. See $rockchip_url"
fi
command -v ffprobe >/dev/null || fail "Install ffprobe alongside FFmpeg. See $rockchip_url"
if ! grep -Eq '^[[:space:]]*V[^[:space:]]*[[:space:]]+h264_rkmpp[[:space:]]' <<< "$encoders"; then
    warn "h264_rkmpp missing. Install ffmpeg-rockchip for your board image: $rockchip_url"
    warn "Live capture with encoder=auto will use software encoding."
fi

if [[ -w /dev/shm && -x /dev/shm ]]; then
    if ! python3 -c 'import shutil; raise SystemExit(shutil.disk_usage("/dev/shm").free < 512 * 1024**2)'; then
        warn "/dev/shm has less than 512 MiB free. See scripts/rk3588/README.md."
    fi
else
    warn "/dev/shm is not writable. Live capture will use the system temporary directory."
fi

if [[ "${1:-}" == --install-systemd ]]; then
    command -v systemctl >/dev/null || fail "Install systemd to enable the backend service."
    command -v curl >/dev/null || fail "Install curl for the Chromium health check."
    command -v chromium >/dev/null || command -v chromium-browser >/dev/null ||
        fail "Install Chromium for desktop autostart."
fi

venv="$repo_dir/backend/.venv"
python3 -m venv "$venv"
"$venv/bin/python" -m pip install "$repo_dir/backend[onnx]"

if [[ ! -f "$repo_dir/frontend/dist/index.html" ]]; then
    command -v npm >/dev/null ||
        fail "Install Node.js with npm or provide a feature-branch frontend/dist build."
    (cd -- "$repo_dir/frontend" && npm ci && npm run build)
fi

service_user="$(id -un)"
groups="$(id -nG "$service_user")"
session_groups="$(id -nG)"
for group in video audio; do
    if [[ " $groups " != *" $group "* ]]; then
        sudo usermod -aG "$group" "$service_user"
    fi
    if [[ " $session_groups " != *" $group "* ]]; then
        warn "Log out and back in (or reboot) to activate the $group group in your session."
    fi
done

if [[ "${1:-}" == --install-systemd ]]; then
    rendered="$(mktemp -d)"
    trap 'rm -f -- "$rendered/referee-irs.service" "$rendered/referee-irs-kiosk.desktop"; rmdir -- "$rendered"' EXIT
    "$venv/bin/python" - "$repo_dir" "$service_user" "$port" "$rendered" <<'PY'
import re
import sys
from pathlib import Path

repo, user, port, destination = sys.argv[1:]
if any(ord(char) < 32 or ord(char) == 127 for char in repo):
    raise SystemExit("Repository path contains a control character.")
if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_.-]*", user):
    raise SystemExit("User name is not supported in a systemd unit.")

path = repo.replace("%", "%%")
systemd_arg = path.replace("\\", "\\\\").replace('"', '\\"')
desktop_arg = re.sub(r'["\x60$\\]', lambda match: "\\" + match[0], path)
desktop_arg = desktop_arg.replace("\\", "\\\\")
templates = Path(repo) / "scripts" / "rk3588"
for name, args in (
    ("referee-irs.service", {"REPO_DIR": path, "EXEC_REPO_DIR": systemd_arg, "USER": user}),
    ("referee-irs-kiosk.desktop", {"REPO_DIR": desktop_arg}),
):
    template = (templates / f"{name}.template").read_text(encoding="utf-8")
    values = {**args, "PORT": port}
    body = re.sub(r"__([A-Z_]+)__", lambda match: values[match[1]], template)
    (Path(destination) / name).write_text(body, encoding="utf-8")
PY

    autostart="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
    install -d -- "$autostart"
    sudo install -m 0644 -- "$rendered/referee-irs.service" /etc/systemd/system/referee-irs.service
    sudo systemctl daemon-reload
    sudo systemctl enable referee-irs.service
    sudo systemctl restart referee-irs.service
    install -m 0644 -- "$rendered/referee-irs-kiosk.desktop" "$autostart/referee-irs-kiosk.desktop"
    printf 'Service and desktop autostart installed. Open http://127.0.0.1:%s/irs\n' "$port"
else
    printf 'Installation complete. See scripts/rk3588/README.md for launch commands.\n'
fi
