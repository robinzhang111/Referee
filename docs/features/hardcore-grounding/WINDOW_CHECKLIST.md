# 深度去虚向实打磨（Hardcore Grounding）窗口清单（`feat/hardcore-grounding`）

> 目标：在投递大厂实习前消除源码与实验层面的 3 处关键短板，验收后合入 `main` 并发布 `v2.3.0`。

## 窗口分工总表（3 个 Codex 窗口 100% 零文件冲突并行）

| 窗口编号与名称 | 平台 | 职责与独占写边界 | 状态 |
|---|---|---|---|
| **`MAIN-00 \| 主线总控（兼 GRD-00）`** | Gemini | 契约冻结、工单签发、全量联调验收、`README.md` 真实消融数据更新与合入 `main` | `✅ 已验收` |
| **`GRD-01 \| 多模态Agent真实FFmpeg抽帧裁剪`** | Codex | 真实 FFmpeg 概览抽帧与像素帧差运动打分、`bbox` 局部裁剪 JPEG Base64 与 VLM 多模态 `image_url` 消息注入（独占 `backend/app/agent/{tools,runner}.py`、`tests/test_agent_real_video_tools.py`） | `✅ 已验收（可归档）` |
| **`GRD-02 \| 后期去混响正向消融与复数FFT`** | Codex | 带直达声保护延迟的后期混响抑制 + C++ 标准复数 `FFT512/IFFT512`（替换 9 次功率探测）+ 多场真实比赛音轨消融报告（独占 `edge/python_eval/{audio_frontend,rir_ablation}.py`、`edge/python_eval/tests/test_audio_frontend_ablation.py`、`edge/cpp/include/edge/audio_frontend.hpp`、`edge/cpp/src/dsp/{fft512.hpp,fft512.cpp,audio_frontend.cpp}`、`edge/cpp/tests/test_audio_frontend_golden.cpp`） | `✅ 已验收（可归档）` |
| **`GRD-03 \| 全栈CI质量门禁与Docker加固`** | Codex | 修复 `edge/Dockerfile` `ca-certificates` 隐患，将 `.github/workflows/ci-quality-gate.yml` 升级为全栈（后端 pytest + 前端 tsc/Vitest + Edge C++ GTest + Quality Gate）流水线（独占 `edge/Dockerfile`、`.github/workflows/ci-quality-gate.yml`、`edge/scripts/tests/test_ci_and_docker_contract.py`） | `✅ 已验收（可归档）` |
