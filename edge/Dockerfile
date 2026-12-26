# From the repository root: docker build -f edge/Dockerfile -t edge-gate .
FROM python:3.11-slim
WORKDIR /workspace
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/workspace EDGE_MULTIMODAL_CLI=/tmp/host/edge_multimodal_cli
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates build-essential cmake ffmpeg libgtest-dev \
    && test -f /usr/src/googletest/CMakeLists.txt \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir numpy pytest onnx onnxruntime pyyaml

COPY models/frame_mn10.onnx models/
COPY edge/python_eval/ edge/python_eval/
ENV EDGE_GOLDEN_DIR=/tmp/artifacts/golden
RUN python -m edge.python_eval.export_mel_backbone --output-dir /tmp/artifacts \
    && python -m edge.python_eval.generate_golden --mel-model /tmp/artifacts/frame_mn10_mel.onnx --output-dir "$EDGE_GOLDEN_DIR"

COPY edge/cpp/ edge/cpp/
RUN cmake -S edge/cpp -B /tmp/host -DBUILD_TARGET=HOST -DBUILD_TESTING=ON -DCMAKE_BUILD_TYPE=Release \
    -DEDGE_GTEST_DIR=/usr/src/googletest -DCMAKE_DISABLE_FIND_PACKAGE_GTest=ON \
    && cmake --build /tmp/host --parallel 2

COPY training/whistle_3090/dataset.py training/whistle_3090/
COPY edge/scripts/ edge/scripts/
COPY .github/workflows/ci-quality-gate.yml .github/workflows/
COPY edge/Dockerfile edge/
CMD ["sh", "-ec", "pytest -q edge/python_eval/tests edge/scripts/tests && ctest --test-dir /tmp/host --output-on-failure && python -B edge/scripts/quality_gate.py --self-check-synthetic"]
