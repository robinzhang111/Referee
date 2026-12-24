#!/usr/bin/env bash
set -euo pipefail

port="${1:-${PORT:-8000}}"
if [[ ! "$port" =~ ^[1-9][0-9]{0,4}$ ]] || (( port > 65535 )); then
    printf 'PORT must be an integer from 1 to 65535.\n' >&2
    exit 1
fi
base_url="http://127.0.0.1:$port"
if ! command -v curl >/dev/null; then
    printf 'Install curl for the backend health check.\n' >&2
    exit 1
fi
if ! browser="$(command -v chromium || command -v chromium-browser)"; then
    printf 'Chromium is missing. Install chromium or chromium-browser.\n' >&2
    exit 1
fi

deadline=$((SECONDS + 60))
until curl --noproxy '*' --fail --silent --max-time 2 "$base_url/api/health" >/dev/null; do
    if (( SECONDS >= deadline )); then
        printf 'Timed out waiting for %s/api/health. Check journalctl -u referee-irs.service.\n' "$base_url" >&2
        exit 1
    fi
    sleep 1
done

exec "$browser" --kiosk --noerrdialogs --disable-infobars \
    --overscroll-history-navigation=0 --touch-events=enabled \
    --autoplay-policy=no-user-gesture-required --no-first-run "$base_url/irs"
