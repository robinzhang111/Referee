# EDGE Phase 5 验收报告（声学前端增强消融 + Docker/CI 质量门禁）

- **验收日期**：2026-12-26
- **验收人**：Antigravity（总控）
- **所属分支**：`feat/edge-cpp-engine`
- **涵盖工单**：
  - **EDGE-WO-009**（Codex `EDGE-06`）：RIR 房间混响合成 + AGC / 流式去混响前端消融 + C++17 零堆分配移植与 `<1e-4` Golden 对齐（[EDGE_WO_009_REPORT.md](EDGE_WO_009_REPORT.md)）
  - **EDGE-WO-010**（Codex `EDGE-07`）：`edge/Dockerfile` + `edge/scripts/quality_gate.py` 准入拦截门禁 + `.github/workflows/ci-quality-gate.yml`（[EDGE_WO_010_REPORT.md](EDGE_WO_010_REPORT.md)）

---

## 1. 验收结论

**准予通过（`EDGE-WO-009`、`EDGE-WO-010` 均标为 `✅ 已验收`）。**

---

## 2. 独立全链路实机复核记录（隔离临时目录）

| 验证项 | 执行范围 | 结果 |
|---|---|---|
| 纯 Mel 骨干导出与 Golden 生成 | `export_mel_backbone` + `generate_golden` | 通过（`mel_max_abs_err = 0.0`，`logits_max_abs_err <= 1.62e-5`） |
| C++17 HOST Release 构建与 CTest | `cmake -G Ninja -DBUILD_TARGET=HOST` + `ctest` | **25/25 passed (100%)**（含 `AudioFrontend.AgcGolden`、`DereverbGolden`、`LongStream`、`Recorder.RealMp4`、`Mel.Golden`） |
| Python-C++ 前端数值对齐 | 160,000 样本逐帧比对（`agc` / `agc_dereverb`） | 最大绝对误差 **`8.9407e-08`**（远低于 `< 1e-4` 门槛），`nm -Cu` 确认零 `new/malloc` |
| Python 全量测试 | `pytest -q edge/python_eval/tests edge/scripts/tests` | **47 passed, 0 failed** (44.68s) |
| 质量门禁合成自检 | `python -B edge/scripts/quality_gate.py --self-check-synthetic` | **`PASSED`（退出码 0）**，4 项规则全绿 |

---

## 3. 实验诚实说明与后续提示
- `EDGE-WO-009` 的消融实测显示，当前去混响档（历史功率平滑系数 `0.9`）在极端强混响低 SNR 下可将误报压至 `0`，但同时过于激进导致漏检；这为后续调优平滑系数与在多场真实标注数据上联合微调提供了明确消融基线，符合严谨算法迭代规范（不盲目默认开启增强）。
- 推送到 GitHub 后，`.github/workflows/ci-quality-gate.yml` 将在云端 `ubuntu-latest` 自动执行 Python + C++ CTest + Quality Gate 全套校验。
