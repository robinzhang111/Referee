# Phase 2 验收报告（`ACCEPT_EDGE_PHASE2`）

- **所属分支**：`feat/edge-cpp-engine`
- **验收窗口**：`[Gemini] EDGE-00 | 端侧C++引擎总控`
- **验收范围**：`EDGE-WO-003`、`EDGE-WO-004`（承接窗口：`[Codex] EDGE-02 | Phase2端侧C++音频引擎`）
- **验收结论**：**✅ 通过（Host 端 `v2.0-edge-cpp` 里程碑全面达标，板端 RKNN/ALSA 实采随硬件就位后复测）**

---

## 1. 写边界与回归核查

- **Git 分支**：`feat/edge-cpp-engine`（未触碰 `main`）。
- **独占写边界**：全部新增/修改代码严格位于 `edge/cpp/{CMakeLists.txt,include,src/audio,src/dsp,src/inference,src/app,tests}/`，交付报告位于 `docs/features/edge-cpp-engine/reports/`；`backend/`、`frontend/`、`edge/python_eval/`、`edge/cpp/src/media/`、`edge/scripts/`、`models/` 均零修改，仓库内无构建缓存残留。
- **Phase 1 回归**：`backend/.venv/Scripts/python.exe -m pytest edge/python_eval/tests -q` — **13 passed in 11.91s**（零回归）。

---

## 2. 独立复跑 C++ GoogleTest / CTest 验收

使用本机 CLion 2026.1 内置工具链（CMake 4.2.2 + Ninja + MinGW GCC 13.1.0 + ONNX Runtime 1.22.0 C API）独立复跑 `ctest`：

```text
Test project C:/Users/ruxua/AppData/Local/Temp/edge02-host-1225/ort-host
 1/10 Test  #1: Engine.MockAndProbe ..............   Passed    0.05 sec
 2/10 Test  #2: Engine.OnnxGolden ................   Passed    0.42 sec
 3/10 Test  #3: Gate.FilterAndHangover ...........   Passed    0.03 sec
 4/10 Test  #4: Fsm.MergeThenFilter ..............   Passed    0.03 sec
 5/10 Test  #5: Mel.Tables .......................   Passed    0.03 sec
 6/10 Test  #6: Mel.Golden .......................   Passed    0.24 sec
 7/10 Test  #7: Ring.Wrap ........................   Passed    0.03 sec
 8/10 Test  #8: Ring.Million .....................   Passed    0.04 sec
 9/10 Test  #9: Audio.GoldenWave .................   Passed    0.03 sec
10/10 Test #10: Cli.MockReplay ...................   Passed    0.09 sec

100% tests passed, 0 tests failed out of 10 (Total Test time = 1.02 sec)
```

---

## 3. 核心指标汇总

| 验收维度 | 指标要求 | 实测结果 | 结论 |
|---|---|---|---|
| SPSC 无锁队列并发 | 100 万采样双线程零丢包/零乱序 | `Ring.Million` 0.04s 通过 | ✅ |
| Hann 窗 & Mel 滤波器组 | 最大绝对误差 `< 1e-5` | `0.0` / `0.0`（逐比特一致） | ✅ |
| C++ 离线 & 流式 Mel vs Golden | 全部 3 组用例 `< 1e-4` | `2.38419e-7`（优于门槛 400×） | ✅ |
| C++ PCM → Mel → ONNX Logits | 全部 3 组用例 `< 1e-4` | `4.76837e-6`（优于门槛 20×） | ✅ |
| 前端门控节能效果 | 静音段跳过推理 | `silence` 推理次数 `1 -> 0`，耗时 `52.62ms -> 22.68ms`，跳过率 `100%` | ✅ |
| 构建双目标隔离 | `HOST` 默认 / `RK3588` 启 ALSA+RKNN | CMake 条件编译隔离清晰，已具备板端代码路径 | ✅ |

---

## 4. 已知边界与 Phase 3 衔接
- Windows HOST 已完整验证 DSP、SPSC、门控、状态机、ORT CPU 推理与性能探针；RK3588 板端 `ALSA` 实采、`librknnrt` NPU 推理及真实板端触发延迟待硬件到货后统一实测。
- Phase 3（`EDGE-03`）直接消费 `edge::TriggerEvent`（含 `trigger_monotonic_ns`、`onset_sec`、`end_sec`、`peak_prob`）构建音视频 GOP 环形缓存与百毫秒无损 Remux 回溯系统。
