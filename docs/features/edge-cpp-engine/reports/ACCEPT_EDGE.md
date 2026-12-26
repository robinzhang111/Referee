# `feat/edge-cpp-engine` 全特性验收报告（`ACCEPT_EDGE`）

- **所属分支**：`feat/edge-cpp-engine`
- **总控窗口**：`[Gemini] EDGE-00 | 端侧C++引擎总控`
- **覆盖范围**：Phase 1（`EDGE-WO-001/002`）、Phase 2（`EDGE-WO-003/004`）、Phase 3（`EDGE-WO-005/006`）、Phase 4（`EDGE-WO-007/008`）
- **验收结论**：**✅ Host 端全特性（Phase 1–4）验收通过（`v1.0-eval` + `v2.0-edge-cpp` + `v3.0-multimodal-trigger` + 真实比赛亚秒级端到端串联与 INT8 真实校准闭环达标，RK3588 板端实机指标待硬件就位后按 `deploy_rk3588.sh` 复测）**

---

## 1. 全量自动化验证结果（总控独立复跑）

| 验证套件 | 命令 | 实测结果 | 备注 |
|---|---|---|---|
| **C++ 全量测试**（Phase 2 + 3 + 4） | `ctest --test-dir $env:TEMP\edge04-wo007\build --output-on-failure` | **22/22 Passed**（23.38s） | 含 `Sliding.SilentAndLimits/MockGolden/OnnxGoldenRealtime/NonIntegralHopAndFinalCandidate/MatchReplay` 及全部 Phase 2/3 测试 |
| **Python 全量测试**（Phase 1 + 4） | `backend/.venv/Scripts/python.exe -m pytest edge/python_eval/tests -v` | **15/15 Passed**（19.44s） | 含只读 SQLite 标注导出、真实比赛 INT8 重校准及全部 Phase 1 评测套件（Phase 3 脚本测试 3/3 亦已验收通过） |
| **写边界与隔离检查** | `git status --short` | 零越界 | 所有新增源码严格隔离在 `edge/` 与 `docs/features/edge-cpp-engine/`，未触碰 `backend/`、`frontend/`、`models/` 与 `main` |

---

## 2. 核心里程碑指标汇总

1. **Phase 1（评测飞轮与量化）**：
   - 纯 Mel 骨干 `frame_mn10_mel.onnx` 与原波形模型端到端最大绝对误差 `1.62e-5 < 1e-4`；
   - Golden 17 文件（`pcm/mel/logits/probs` + 滤波器组/Hann 窗 + `manifest.json`）SHA-256 与维度回验 100% 通过；
   - ONNX INT8（QDQ）体积压缩 70%（`11.95 MB -> 3.55 MB`），并备齐 RK3588 `convert_to_rknn.py` 转换包。
2. **Phase 2（C++17 流式音频引擎）**：
   - SPSC 无锁队列 100 万采样双线程并发零丢包；
   - C++ 离线/流式 Mel 与 Golden 最大绝对误差 `2.38419e-7`，PCM → C++ Mel → ONNX Runtime C API logits 最大绝对误差 `4.76837e-6`（均远优于 `< 1e-4`）；
   - 静音门控跳过率 `100%`（推理 `1 -> 0`）。
3. **Phase 3（音视频多模态回溯与飞轮闭合）**：
   - 30s 8 Mbps GOP 环形缓存压测峰值 `10,033,233 B <= 12 MiB`，整组淘汰 20 个 GOP，头部恒为 IDR；
   - 30s HOST 拷机 `21/21` 事件 100% 落盘（零丢弃、零失败），Remux Mean `164.632 ms` / P95 `173.001 ms`，`ffprobe` 验证 H.264 + AAC 完整可解；
   - `backflow_event.py` 成功从 `.mp4/.json` 抽取出 16kHz mono PCM16 WAV 并产出兼容 `training/whistle_3090/dataset.py` 的 `hard_negatives.csv`。
4. **Phase 4（真实比赛亚秒级滑窗串联 & INT8 真实校准）**：
   - **真实 WCBA 比赛端到端串联（`edge_realtime_cli`）**：`hop=0.5s` 实测检出标注 `21.08s` 哨声（峰值 `21.16s`，实时触发延迟 **`858.835 ms`**，门控跳过率 **`74.65%`**，全速 `RTF = 0.0195`，Remux P95 **`85.76 ms`**）；`ffprobe` 逐包 SHA-256 比对确认切出的 HEVC 比赛片段 **683/683 视频包与原片完全一致（真·零重编码）**。
   - **真实比赛音轨 INT8 重校准（`real_match_benchmark.py`）**：相对合成校准，真实比赛校准在留出窗上将 **Logits MAE 降低 76.14%**（`2.135 -> 0.509`），**最大概率绝对误差降低 48.41%**（`0.622 -> 0.321`），余弦相似度由 `0.949` 升至 **`0.9925`**；WCBA 视频 1 `clean` 条件下 FP32 与 INT8 均达成 `Recall=1.0, F1=1.0, FA/h=0`。

---

## 3. RK3588 板端实机待验清单（上板后执行）
1. 将 `data/edge_phase1_artifacts/quant/` 拷贝至 Linux x86_64 RKNN-Toolkit2 环境运行 `convert_to_rknn.py` 产出 `frame_mn10_mel_int8.rknn`。
2. 在 RK3588 板端运行 `bash edge/scripts/deploy_rk3588.sh --check-only && bash edge/scripts/deploy_rk3588.sh --build` 验证 `ALSA`、`librknnrt`、`librockchip_mpp`、`libavformat` 实机编译与推理。
3. 执行 `edge/scripts/soak_test.py --duration-sec 86400 --trigger-interval-sec 5` 完成 24 小时实机拷机（注意预留 ~174 GB 磁盘空间）。
