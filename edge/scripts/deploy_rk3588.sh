#!/usr/bin/env bash
set -eu
mode=${1:---build}
case "$mode" in
    --check-only|--build|--start) ;;
    *) echo "Usage: $0 [--check-only|--build|--start]" >&2; exit 2 ;;
esac
failed=0
command -v cmake || { echo "Missing cmake" >&2; failed=1; }
has_pkg() {
    command -v pkg-config >/dev/null && pkg-config "$@"
}
if command -v g++ >/dev/null; then
    compiler=g++
elif command -v aarch64-linux-gnu-g++ >/dev/null; then
    compiler=aarch64-linux-gnu-g++
else
    echo "Missing g++ or aarch64-linux-gnu-g++" >&2
    failed=1
fi
for lib in rknnrt rockchip_mpp avformat avcodec avutil asound; do
    if has_pkg --exists "lib$lib" || has_pkg --exists "$lib" ||
       { command -v ldconfig >/dev/null && ldconfig -p | grep -Fq "lib$lib.so"; }; then
        echo "Found lib$lib"
    else
        echo "Missing lib$lib" >&2
        failed=1
    fi
done
if ! has_pkg --atleast-version=60 libavformat && ! command -v ffmpeg; then
    echo "Install ffmpeg or libavformat >= 60 development packages" >&2
    failed=1
fi
if [ "$failed" -ne 0 ]; then exit 1; fi
if [ "$mode" = --check-only ]; then exit 0; fi

src=$(cd "$(dirname "$0")/../cpp" && pwd)
build=${EDGE_BUILD_DIR:-${TMPDIR:-/tmp}/edge-rk3588-$UID}
cmake -S "$src" -B "$build" -DCMAKE_CXX_COMPILER="$compiler" -DBUILD_TARGET=RK3588 \
    -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF -DEDGE_ENABLE_MPP=ON -DEDGE_ENABLE_AVFORMAT=ON
cmake --build "$build" --target edge_multimodal_cli -j 4
if [ "$mode" = --start ]; then
    mkdir -p "$build/events"
    nohup "$build/edge_multimodal_cli" --out-dir "$build/events" --duration-sec 86400 \
        >"$build/soak.log" 2>&1 </dev/null &
    echo "PID $! log $build/soak.log"
fi
