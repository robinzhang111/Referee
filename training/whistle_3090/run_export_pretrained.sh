#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 6 ]]; then
    echo "Usage: bash run_export_pretrained.sh PRETRAINEDSED_DIR FRAME_PT CED_DIR CED_PT AUDIOSET_CSV NEW_OUTPUT_DIR" >&2
    exit 2
fi
kit_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
python_bin="${WHISTLE_PYTHON:-python}"
out="$6"
mkdir -- "$out"
"$python_bin" -B "$kit_dir/export_onnx.py" --model frame_mn10 --source "$1" --weights "$2" --audioset-labels "$5" --output-dir "$out"
"$python_bin" -B "$kit_dir/export_onnx.py" --model ced_tiny --source "$3" --weights "$4" --audioset-labels "$5" --output-dir "$out"
tar -C "$out" -czf "$out/whistle_pretrained.tar.gz" -- \
    frame_mn10.onnx frame_mn10.meta.json frame_mn10.training.meta.json \
    ced_tiny.onnx ced_tiny.meta.json ced_tiny.training.meta.json
echo "Package: $out/whistle_pretrained.tar.gz"
