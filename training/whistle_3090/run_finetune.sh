#!/usr/bin/env bash
set -euo pipefail

kit_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
python_bin="${WHISTLE_PYTHON:-python}"
if [[ $# -eq 0 || "${1:-}" == "--help" || "${1:-}" == "-h" ]]; then
    exec "$python_bin" -B "$kit_dir/finetune.py" --help
fi
manifest_args=()
args=("$@")
for ((i=0; i<${#args[@]}; i++)); do
    case "${args[i]}" in
        --manifest)
            if (( i + 1 >= ${#args[@]} )); then
                echo "Missing --manifest value" >&2
                exit 2
            fi
            manifest_args+=("--manifest" "${args[i+1]}")
            i=$((i + 1))
            ;;
        --manifest=*|--allow-single-match-split)
            manifest_args+=("${args[i]}")
            ;;
    esac
done
"$python_bin" -B "$kit_dir/dataset.py" "${manifest_args[@]}"
exec "$python_bin" -B "$kit_dir/finetune.py" "$@"
