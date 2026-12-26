# Referee 端侧实时声学感知与多模态回溯系统规格书（SPEC）

- **所属分支**：`feat/edge-cpp-engine`（基于 `main` `v2.0.0` 独立演进，严格隔离在顶层 `edge/`，不破坏现有 `backend/` 与 `frontend/`）
- **特性总控窗口**：`[Gemini] EDGE-00 | 端侧C++引擎总控`（纯算法/端侧工程，无前端，Gemini 专职总控、契约冻结与验收）
- **目标硬件**：LubanCat 5（RK3588，ARM64 Linux，4×A76 + 4×A55，6 TOPS NPU，MPP 硬编解码 VPU）
- **开发策略**：Host-First（先在 Windows / 实验室 Linux 宿主机跑通离线评测与 Host 端 C++ 流式引擎 + Golden `< 1e-4` 对齐），板子就位后再切 `TARGET=RK3588` 实机压测。

---

## 1. 总体闭环架构（Phase 1 → Phase 2 → Phase 3 严格串行推进）

```text
[Phase 1: 离线评测 Harness 与量化飞轮] ──静态Mel模型 & Golden对齐数据──▶ [Phase 2: RK3588 C++ 流式实时音频引擎]
                  ▲                                                                    │
                  │ 误触发/漏检样本回流 (Hard Negative)                                  │ 实时事件 Trigger + 单调时钟戳
                  └─────────────────────── [Phase 3: 音视频同步与 Trigger 回溯系统] ◀────┘
```

---

## 2. 分阶段核心模块与验收指标

### Phase 1：高噪声鲁棒性评测 Harness 与量化数据飞轮（`edge/python_eval/`，里程碑标签 `v1.0-eval`）
- **多信噪比动态加噪合成器**：将真实哨声与强干扰负样本（欢呼、拍球、尖叫、风噪、环境底噪）按 `-5 / 0 / 5 / 10 dB` 梯度固定随机种子动态混合。
- **工业级评测 Harness CLI**：单条命令自动化统计与输出 **`Recall vs. FA/h`（每小时误报次数）** 曲线、最优工作点阈值及 Markdown/JSON 基准报告。
- **纯骨干拆分与多后端量化导出**：将 `frame_mn10` 导出为 **「静态 Mel 频谱输入 → Logits 输出」** 的纯骨干模型，打通 `PyTorch (FP32) → ONNX (FP32 / INT8) → RKNN (INT8)` 链路并产出精度掉点对照表。
- **跨语言 Golden 对齐包**：导出标准 `pcm / mel / logits` 中间产物及冻结预处理参数（采样率、窗长、步长、Mel 滤波器组），作为 Phase 2 C++ 数值对齐基准。
- **难例回流工具**：支持将误报片段一键切分归档入 Hard Negative 训练集并触发增量微调回归。

### Phase 2：RK3588 端侧 C++ 流式实时音频推理引擎（`edge/cpp/`，里程碑标签 `v2.0-edge-cpp`）
- **CMake 双目标**：同时支持 `BUILD_TARGET=HOST`（宿主机直接编译调试与 GoogleTest）与 `BUILD_TARGET=RK3588`（ARM64 板端/交叉编译）。
- **无锁流水线与零堆分配**：`AudioSource` 纯虚抽象（WAV 模拟实时推流 + Linux ALSA `libasound`）、SPSC 无锁环形队列、主循环禁止高频 `new/malloc`。
- **流式 Mel 提取器 + 数值对齐**：C++17 实现与 Phase 1 完全一致的流式 STFT/Mel 计算，GoogleTest 校验与 Golden 特征最大绝对误差 **`< 1e-4`**。
- **前端门控 + 双后端 + 防抖状态机**：高通滤波 + 能量门控/VAD 静音休眠；统一 `InferenceEngine` 抽象（`ONNX Runtime C++` CPU 对照 + `librknnrt` NPU）；滞回防抖状态机抑制毛刺误报。
- **内置性能探针**：统计 Mean/P95/P99 延迟、实时率（RTF）、CPU 与 RSS 内存占用，产出 `CPU vs NPU` 与 `门控开/关` 对照表。

### Phase 3：声学 Trigger 与音视频多模态事件回溯系统（`edge/cpp/src/media/`，`edge/scripts/`，里程碑标签 `v3.0-multimodal-trigger`）
- **硬件采集与编码抽象**：`VideoSource` 与编码器抽象（宿主机 H.264 模拟流 + RK3588 `librockchip_mpp` 硬件编码，禁止内存缓存未压缩 YUV 裸帧）。
- **GOP 关键帧对齐压缩环形缓存**：保留前 10 秒压缩 Packet，严格按 IDR/GOP 边界淘汰切片，内存占用控制在 `~10 MB` 量级。
- **单调时钟同步与百毫秒无损 Remux**：音视频统一 `CLOCK_MONOTONIC` 打标；Trigger 触发后由独立异步落盘线程调用 `libavformat` 零重编码封装 `[T-5s, T+5s]` `.mp4` + `.json` 元数据。
- **难例回流与 24 小时拷机压测**：误触发事件包一键抽取音频回流 Phase 1，长时间运行内存平稳无泄漏、不丢事件。

---

## 3. 全局工程约束
1. **Host-First Mockability**：所有硬件强依赖（ALSA / RKNN / MPP）必须纯虚接口抽象并提供宿主机模拟后端，90% 逻辑无需上板即可高频单测。
2. **实时路径禁阻塞/禁堆分配**：采集、DSP 与推理主循环禁止写磁盘和反复 `malloc/free`，所有封装与日志落盘均走异步消费者线程。
3. **测试驱动对齐**：Phase 2 编码前必须先跑通 Phase 1 Golden 导出；C++ 特征与推理必须通过 GoogleTest `< 1e-4` 对齐后再接真实硬件流。
