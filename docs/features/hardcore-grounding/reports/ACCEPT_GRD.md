# 深度去虚向实打磨（Hardcore Grounding）整体验收报告（ACCEPT_GRD）

- **验收日期**：2026-12-26
- **所属分支**：`feat/hardcore-grounding`（验收通过，准予合入 `main` 发 `v2.3.0`）
- **涵盖工单**：
  - **`GRD-WO-001`**（Codex `GRD-01`）：多模态 Agent 真实 FFmpeg 320px 概览抽帧、灰度像素帧差运动打分、归一化 `bbox` 高清裁剪 JPEG Base64、OpenAI Vision `image_url` 消息注入与 `traces.jsonl` 防 Base64 膨胀脱敏（[GRD_WO_001_REPORT.md](GRD_WO_001_REPORT.md)）
  - **`GRD-WO-002`**（Codex `GRD-02`）：C++17 `Fft512` 升级标准复数 `ForwardReal/InverseReal`（每帧 1 正 + 1 逆替换 9 次探测 Hack，`AudioFrontend.LongStream` 实测由 `1.89s` 降至 `0.50s`，提速 **3.8×**）、50 ms 直达声保护延迟后期混响抑制 + 250 Hz/4× AGC 调优 + 12 声真实比赛音轨 × 9 组远场强混响低 SNR 消融实测（[GRD_WO_002_REPORT.md](GRD_WO_002_REPORT.md)）
  - **`GRD-WO-003`**（Codex `GRD-03`）：`edge/Dockerfile` 补齐 `ca-certificates` + `/usr/src/googletest` 离线源码构建，`.github/workflows/ci-quality-gate.yml` 升级为全栈四合一 CI 质量门禁（[GRD_WO_003_REPORT.md](GRD_WO_003_REPORT.md)）

---

## 1. 实机全量验收结果

| 验证项 | 命令 / 范围 | 结果 |
|---|---|---|
| 后端依赖与 Agent/Harness 套件 | `pip check` + `test_agent_real_video_tools.py` + `test_agent_runtime.py` + `test_eval_harness_evolve.py` | **42 passed, 0 failed** (7.29s) |
| Edge C++17 HOST Release 构建与 CTest | `cmake -G Ninja -DBUILD_TARGET=HOST` + `ctest` | **25/25 passed (100%)**（`AgcGolden 5.96e-08`，`DereverbGolden 1.19e-07`，`Mel.Golden 2.38e-07`，`nm -Cu` 零 `new/malloc`） |
| Edge Python 评测 + CI/Docker 契约测试 | `pytest -q edge/python_eval/tests edge/scripts/tests`（总控同步 `test_quality_gate.py::test_workflow` 四合一契约后） | **53 passed, 0 failed** (55.50s) |
| 质量门禁合成自检 | `python -B edge/scripts/quality_gate.py --self-check-synthetic` | **`PASSED`（退出码 0）** |
| 真实 12 声比赛音轨 × 9 组远场强混响消融（DRR `-6 dB`，RT60 `0.6/1.0/1.4s`，SNR `-5/0/5 dB`） | `rir_ablation --auto-discover-local-matches` | **`none`**：Recall `54.63%` / FA/h `208.33` / F1 `0.6146`<br>**`agc`**：Recall **`64.81%`**（+10.2%）/ FA/h **`175.00`**（-16.0%）/ F1 **`0.7035`**（+8.9%）<br>**`agc_dereverb`**：Recall `55.56%` / FA/h `183.33` / F1 `0.6316` |
