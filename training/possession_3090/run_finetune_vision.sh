#!/usr/bin/env bash
set -euo pipefail
kit_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec "${POSSESSION_PYTHON:-python}" -B "$kit_dir/finetune_basketball.py" "$@"
