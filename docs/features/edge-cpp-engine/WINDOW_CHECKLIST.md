# 端侧评测飞轮与 RK3588 C++ 实时引擎 窗口清单（`feat/edge-cpp-engine`）

> 规则：本特性无前端（适用 `multi-window-orchestrator` 无前端模式），Gemini 专职总控、契约冻结与验收；Codex 分窗口承担实施。所有窗口共用 `feat/edge-cpp-engine` 分支与独占目录边界。

## 窗口分工总表

| 窗口编号与名称 | 平台 | 职责与独占写边界 | 当前状态 |
|---|---|---|---|
| **`EDGE-00 \| 端侧C++引擎总控`** | Gemini | 全局架构、预处理与接口契约冻结、工单签发、全量验收与版本打标（独占 `docs/features/edge-cpp-engine/`） | `待开启（新开窗口接手）` |
| **`EDGE-01 \| Phase1评测飞轮与量化`** | Codex | 动态加噪、`Recall-FA/h` Harness、纯 Mel 骨干 ONNX/RKNN 导出、Golden 数据生成与难例回流（独占 `edge/python_eval/`） | `待 EDGE-00 签发` |
| **`EDGE-02 \| Phase2端侧C++音频引擎`** | Codex | CMake 双目标、WAV/ALSA 输入、SPSC 无锁队列、流式 Mel + GTest `<1e-4` 对齐、门控 VAD、ONNX/RKNN 双后端与性能探针（独占 `edge/cpp/{CMakeLists.txt,include,src/audio,src/dsp,src/inference,src/app,tests}/`） | `待 Phase 1 通过后签发` |
| **`EDGE-03 \| Phase3音视频回溯与上板`** | Codex | 模拟/MPP 视频流、GOP 压缩环形缓存、`CLOCK_MONOTONIC` 同步、`libavformat` 零重编码 Remux 与拷机部署脚本（独占 `edge/cpp/src/media/`、`edge/scripts/`） | `待 Phase 2 通过后签发` |

## 特性工单进度（`docs/features/edge-cpp-engine/work-orders/`）

| 工单编号 | 阶段 | 承接窗口 | 目标 | 状态 |
|---|---|---|---|---|
| `EDGE-WO-001` | Phase 1 | `EDGE-01` | 多信噪比动态加噪、`Recall vs. FA/h` 评测 Harness 与难例回流 CLI | `待 EDGE-00 签发` |
| `EDGE-WO-002` | Phase 1 | `EDGE-01` | 纯 Mel 骨干 ONNX/RKNN 导出、精度掉点基准与 Golden 对齐包生成器 | `待 EDGE-00 签发` |
| `EDGE-WO-003` | Phase 2 | `EDGE-02` | CMake 双目标骨架、AudioSource、SPSC 无锁队列、C++ 流式 Mel 与 `<1e-4` Golden 对齐 | `待 Phase 1 验收` |
| `EDGE-WO-004` | Phase 2 | `EDGE-02` | 前端能量门控、ONNX/RKNN 双后端、防抖状态机与延迟/RTF 性能探针 | `待 EDGE-00 签发` |
| `EDGE-WO-005` | Phase 3 | `EDGE-03` | VideoSource/MPP 抽象、GOP 关键帧压缩环形缓存与单调时钟对齐 | `待 Phase 2 验收` |
| `EDGE-WO-006` | Phase 3 | `EDGE-03` | 异步 `libavformat` 无损 MP4/JSON 落盘、误报回流与拷机部署脚本 | `待 EDGE-00 签发` |
