#!/usr/bin/env bash
set -euo pipefail
kit_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
python_bin="${POSSESSION_PYTHON:-python}"
yolo=()
wasb=()
optional=false
for arg in "$@"; do
    if [[ "$arg" == "--wasb" && "$optional" == false ]]; then
        optional=true
    elif [[ "$optional" == true ]]; then
        wasb+=("$arg")
    else
        yolo+=("$arg")
    fi
done
"$python_bin" -B "$kit_dir/export_basketball_onnx.py" --kind yolo "${yolo[@]}"
if [[ "$optional" == true ]]; then
    "$python_bin" -B "$kit_dir/export_basketball_onnx.py" --kind wasb "${wasb[@]}"
fi
