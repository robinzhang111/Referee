# 端侧评测飞轮与 RK3588 C++ 实时引擎 窗口清单（`feat/edge-cpp-engine`）

> 规则：本特性无前端（适用 `multi-window-orchestrator` 无前端模式），Gemini 专职总控、契约冻结与验收；Codex 分窗口承担实施。所有窗口共用 `feat/edge-cpp-engine` 分支与独占目录边界。

## 窗口分工总表

| 窗口编号与名称 | 平台 | 职责与独占写边界 | 当前状态 |
|---|---|---|---|
| **`EDGE-00 \| 端侧C++引擎总控`** | Gemini | 全局架构、预处理与接口契约冻结、工单签发、全量验收与版本打标（独占 `docs/features/edge-cpp-engine/`） | `✅ 全特性（Phase 1-4）Host 验收通过（可合入 main）` |
| **`EDGE-01 \| Phase1评测飞轮与量化`** | Codex | 动态加噪、`Recall-FA/h` Harness、纯 Mel 骨干 ONNX/RKNN 导出、Golden 数据生成与难例回流（独占 `edge/python_eval/`） | `✅ 已验收（v1.0-eval，可归档）` |
| **`EDGE-02 \| Phase2端侧C++音频引擎`** | Codex | CMake 双目标、WAV/ALSA 输入、SPSC 无锁队列、流式 Mel + GTest `<1e-4` 对齐、门控 VAD、ONNX/RKNN 双后端与性能探针（独占 `edge/cpp/{CMakeLists.txt,include,src/audio,src/dsp,src/inference,src/app,tests}/`） | `✅ 已验收（v2.0-edge-cpp Host，可归档）` |
| **`EDGE-03 \| Phase3音视频回溯与上板`** | Codex | 模拟/MPP 视频流、GOP 压缩环形缓存、`CLOCK_MONOTONIC` 同步、`libavformat` 零重编码 Remux、难例回流与拷机部署脚本（独占 `edge/cpp/include/edge/media/`、`edge/cpp/src/media/`、`edge/cpp/tests/test_media_*.cpp`、`edge/scripts/`，及向 `edge/cpp/CMakeLists.txt` 追加 Phase 3 目标） | `✅ 已验收（v3.0-multimodal-trigger Host，可归档）` |
| **`EDGE-04 \| Phase4亚秒级滑窗与真流串联`** | Codex | 10s 静态模型亚秒级滑窗检测器、真实比赛 MP4 同步喂流器、统一守护 CLI `edge_realtime_cli` 与端到端延迟测试（独占 `edge/cpp/` 新增文件与 `CMakeLists.txt` 末尾追加） | `✅ 已验收（可归档）` |
| **`EDGE-05 \| Phase4真实比赛基准与INT8重校准`** | Codex | 只读 SQLite 标注导出、真实比赛音轨 INT8 重校准、真实比赛 FP32 vs INT8 与多 SNR Recall-FA/h 基准报告（独占 `edge/python_eval/{export_sqlite_gt,real_match_benchmark}.py` 与对应测试） | `✅ 已验收（可归档）` |
| **`EDGE-06 \| Phase5声学前端消融与C++对齐`** | Codex | RIR 混响合成、AGC/流式去混响消融评测与 C++17 零堆分配移植 `<1e-4` 对齐（独占 `edge/python_eval/{audio_frontend,rir_ablation}.py`、`edge/cpp/{include/edge/audio_frontend.hpp,src/dsp/audio_frontend.cpp,tests/test_audio_frontend_golden.cpp}`） | `✅ 已验收（可归档）` |
| **`EDGE-07 \| Phase5容器化与CI质量门禁`** | Codex | `edge/Dockerfile`、`edge/scripts/quality_gate.py` 与 `.github/workflows/ci-quality-gate.yml` 评测准入拦截流水线（独占 `edge/Dockerfile`、`edge/scripts/quality_gate.py`、`.github/workflows/`） | `✅ 已验收（可归档）` |

## 特性工单进度（`docs/features/edge-cpp-engine/work-orders/`）

| 工单编号 | 阶段 | 承接窗口 | 目标 | 状态 |
|---|---|---|---|---|
| `EDGE-WO-001` | Phase 1 | `EDGE-01` | 多信噪比动态加噪、`Recall vs. FA/h` 评测 Harness 与难例回流 CLI | `✅ 已验收` |
| `EDGE-WO-002` | Phase 1 | `EDGE-01` | 纯 Mel 骨干 ONNX/RKNN 导出、精度掉点基准与 Golden 对齐包生成器 | `✅ 已验收` |
| `EDGE-WO-003` | Phase 2 | `EDGE-02` | CMake 双目标骨架、AudioSource、SPSC 无锁队列、C++ 流式 Mel 与 `<1e-4` Golden 对齐 | `✅ 已验收` |
| `EDGE-WO-004` | Phase 2 | `EDGE-02` | 前端能量门控、ONNX/RKNN 双后端、防抖状态机与延迟/RTF 性能探针 | `✅ 已验收` |
| `EDGE-WO-005` | Phase 3 | `EDGE-03` | VideoSource/MPP 抽象、GOP 关键帧压缩环形缓存与单调时钟对齐 | `✅ 已验收` |
| `EDGE-WO-006` | Phase 3 | `EDGE-03` | 异步 `libavformat` 无损 MP4/JSON 落盘、误报回流与拷机部署脚本 | `✅ 已验收` |
| `EDGE-WO-007` | Phase 4 | `EDGE-04` | 亚秒级静态滑窗推理、真实 MP4 同步喂流与统一多模态守护 CLI | `✅ 已验收` |
| `EDGE-WO-008` | Phase 4 | `EDGE-05` | 只读 SQLite 标注导出、真实比赛 INT8 重校准与 Recall-FA/h 基准报告 | `✅ 已验收` |
| `EDGE-WO-009` | Phase 5 | `EDGE-06` | 声学前端增强消融闭环（RIR 混响 + AGC + 流式去混响 + C++ `<1e-4` 对齐） | `✅ 已验收` |
| `EDGE-WO-010` | Phase 5 | `EDGE-07` | Docker 容器化与 GitHub Actions 自动化评测拦截门禁（Quality Gate） | `✅ 已验收` |
