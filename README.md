# 临场 · Referee Review V2

[![CI Quality Gate](https://github.com/robinzhang111/Referee/actions/workflows/ci-quality-gate.yml/badge.svg)](https://github.com/robinzhang111/Referee/actions/workflows/ci-quality-gate.yml)

**面向真实篮球裁判复盘与端侧实时声学感知的开源全栈工程平台**：融合 **离线哨声驱动自动截片工作台**、**多模态判罚复盘 Agent 与 Harness 自进化评测闭环**，以及 **RK3588 C++17 无锁流式推理与多模态回溯引擎**。

> 已在真实 WCBA / 校园篮球比赛录像中落地试用，并支持一键打包为 Windows 零依赖便携绿色版分发给一线裁判员离线使用。

---

## 核心架构总览

```mermaid
flowchart TB
    subgraph Studio["1. 桌面 / Web 复盘工作台 (FastAPI + SQLite + React 19 + FFmpeg)"]
        Media["零拷贝本机大视频直连 / 上传\n(Alembic 0006, 外部原片零误删)"] --> Whistle["混合哨声引擎 hybrid_whistle\n(Goertzel 物理窄带 + 微调 frame_mn10 ONNX\n帧级缓存 39ms 瞬切灵敏度)"]
        Whistle --> Clip["自动双向定界截片 & 复盘库\n(Canvas 关键帧画圈标注 / 快捷 ±2s 重切\nHTML/PDF 赛后简报 / ZIP 教学包)"]
        Clip --> Flywheel["一键导出 3090 微调数据包\n(正样本 + 忽略误报 Hard Negatives)"]
    end

    subgraph AgentPlatform["2. 多模态判罚 Agent 与 Harness 自进化平台 (/agent-eval)"]
        Clip --> Agent["多模态 Video Agent\n(4 原子工具 + FIBA 规则 RAG)"]
        Agent --> Trace["全链路 JSONL Trace 可观测\n(工具耗时 / Token / 规则引用)"]
        Trace --> Harness["离线评测 Harness & Badcase 自动聚类归因\n→ 策略 A/B 回归防退化准入门禁 (PROMOTED / REJECTED)"]
    end

    subgraph EdgeCpp["3. 声学前端消融与 RK3588 C++17 端侧实时引擎 (edge/)"]
        Eval["Phase 1: RIR 混响 + 多 SNR (-5~10 dB)\nAGC/去混响消融 + Recall-FA/h + INT8 量化 + Golden"] --> Cpp["Phase 2-4: Modern C++17 流式引擎\n(SPSC 无锁队列 / 零堆分配 DSP+Mel <1e-4 对齐\nONNX CPU & RKNN NPU / 亚秒级滑窗)"]
        Cpp --> Trigger["Phase 3: Audio Trigger + GOP 压缩环形缓存\n(CLOCK_MONOTONIC 同步 / libavformat 零重编码 MP4)"]
    end
```

---

## 核心工程亮点与实测指标

| 维度 | 核心能力与工程实现 | 实测验证数据 |
|---|---|---|
| **真实篮球哨声微调与提速** | 物理窄带（Goertzel 纯音度/自适应底噪）+ 篮球域微调 `frame_mn10.onnx` 融合检测；双路帧级特征 NPZ 原子缓存 | 5 场真实比赛严格 `±0.25s` **F1 = 0.875**（4 场 100%）；74.3s WCBA 视频 3 档灵敏度切换由 `3,460 ms` 降至 **38.8–41.8 ms**（提速 ~85×） |
| **多模态 Agent + Harness 自进化** | FIBA 规则本地混合检索 RAG + 真实 FFmpeg 320px 概览抽帧/帧差运动打分 + `bbox` 高清接触区 JPEG Base64 裁剪注入 OpenAI Vision + JSONL 脱敏 Trace + Badcase 自动归因 + 策略 A/B 防退化准入 | Agent & Harness 专项 **42 passed**（全量后端 **567+ passed**）；正向策略 `PROMOTED`，退化策略精准拦截 `REJECTED`（`regressions=4`），Trace 严禁 Base64 膨胀 |
| **声学前端消融与 C++17 跨语言对齐** | 球馆 RIR 混响（DRR `-6 dB`，RT60 `0.6–1.4s`）+ `-5/0/5 dB` 多 SNR 消融；250 Hz 高通 + 4× AGC 与 50 ms 保护延迟后期混响抑制；C++17 标准复数 `FFT512/IFFT512`（1 正 + 1 逆，零堆分配）+ SPSC 无锁队列 | 12 声真实比赛哨声 × 9 组远场强混响消融：**AGC 使 Recall 由 `54.6%` 提至 `64.8%`（+10.2%）、F1 由 `0.615` 提至 `0.704`、FA/h 降 16%**；160,000 样本 C++ 对齐误差 **`5.96e-08` / `1.19e-07`**（`< 1e-4`），长流处理提速 **3.8×**；**25/25 CTest** 全绿 |
| **全栈自动化质量门禁与绿色分发** | GitHub Actions 四合一全栈 CI（后端 `pytest` + 前端 `tsc/Vitest` + Edge C++ `CTest` + `quality_gate.py` 拦截）+ 离线 GTest `edge/Dockerfile`；Windows 零依赖便携绿色包（含 32 MB `--app-only` 增量包） | `edge/python_eval` + `edge/scripts` **53/53 passed**；前端 **10/10 文件 64 passed**；独立 `uvicorn` E2E 冒烟 **13/13**；绿色便携 ZIP 约 **169 MB** |

---

## 仓库目录结构

```text
referee-review-v2/
├── backend/                 # FastAPI + SQLAlchemy 2.x + Alembic + 检测器插件 + 多模态 Agent & Eval Harness
├── frontend/                # React 19 + Vite + TypeScript 复盘工作台、Canvas 标注器与 /agent-eval Trace 看板
├── edge/
│   ├── python_eval/         # Phase 1 & 5: RIR/多SNR合成、AGC/去混响消融、Recall-FA/h、ONNX/RKNN 量化、Golden 生成
│   ├── cpp/                 # Phase 2–4: CMake (HOST / RK3588) C++17 流式音频引擎、GOP 压缩回溯与 GoogleTest
│   ├── scripts/             # quality_gate.py 准入拦截、24h 拷机、难例回流与 RK3588 部署脚本
│   └── Dockerfile           # 端侧评测与 C++ 构建容器
├── models/                  # 当前启用的篮球微调版 frame_mn10.onnx 与 ced_tiny.onnx 权重及 sidecar 元数据
├── training/                # 实验室 RTX 3090 哨声微调与篮球视觉（YOLO/WASB）导出工具包
├── scripts/                 # Windows 零依赖便携包构建器、活体自检、阈值调优与 E2E 冒烟
├── tests/                   # 后端 API、数据库迁移、Agent/Harness 与便携包全量测试套件
├── docs/                    # 架构总纲、API 契约、裁判试用指南及各特性分支 SPEC / 验收报告
└── .github/workflows/       # GitHub Actions 自动化测试与模型质量拦截门禁 (ci-quality-gate.yml)
```

---

## 快速上手

### 1. 启动本地复盘工作台（Windows）

```powershell
# 1) 创建 Python 3.11+ 虚拟环境并安装依赖
python -m venv backend\.venv
Set-Location backend
& '.\.venv\Scripts\python.exe' -m pip install -e '.[dev]'

# 2) 构建前端静态资源
Set-Location ..\frontend
npm install
npm run build

# 3) 返回根目录一键启动（自动端口探测、单实例锁、Alembic 迁移并打开浏览器）
Set-Location ..
.\start.cmd
```

- 面向裁判员的免安装便携包使用说明见：[docs/USER_GUIDE_TRIAL.md](docs/USER_GUIDE_TRIAL.md)
- 打包 Windows 零依赖绿色版或 32 MB 增量补丁见：[docs/PORTABLE_RELEASE.md](docs/PORTABLE_RELEASE.md)

### 2. 运行自动化验证与端侧 C++ / 质量门禁

```powershell
# 后端全量测试（562+ 用例）
Set-Location backend
& '.\.venv\Scripts\python.exe' -B -m pytest -q -p no:cacheprovider ..\tests tests

# 前端类型检查与单测（64 用例）
Set-Location ..\frontend
npx tsc --noEmit && npm run test

# 端侧评测与质量拦截门禁自检
Set-Location ..
& 'backend\.venv\Scripts\python.exe' -B -m pytest -q -p no:cacheprovider edge/python_eval/tests edge/scripts/tests
& 'backend\.venv\Scripts\python.exe' -B edge/scripts/quality_gate.py --self-check-synthetic
```

```bash
# Linux / Docker 一键构建并验证 C++17 HOST 引擎与全套质量门禁
docker build -f edge/Dockerfile -t referee-edge-gate .
docker run --rm referee-edge-gate
```

---

## 演进分支与文档索引

- **多特性分支分级分治协作规范**：[docs/FEATURE_BRANCH_GUIDE.md](docs/FEATURE_BRANCH_GUIDE.md)
- **桌面工作台里程碑总表（M1–M11）**：[docs/ROADMAP.md](docs/ROADMAP.md)
- **多模态判罚 Agent & Harness 自进化验收报告**：[ACCEPT_AGT.md](docs/features/agent-eval-harness/reports/ACCEPT_AGT.md)
- **端侧 C++17 引擎与声学前端消融验收报告**：[ACCEPT_EDGE.md](docs/features/edge-cpp-engine/reports/ACCEPT_EDGE.md) · [ACCEPT_EDGE_PHASE5.md](docs/features/edge-cpp-engine/reports/ACCEPT_EDGE_PHASE5.md) · [ACCEPT_GRD.md](docs/features/hardcore-grounding/reports/ACCEPT_GRD.md)
- **独立特性分支（待板端硬件实测）**：`feat/rk3588-live-irs`（RK3588 场边实时 IRS 触控大屏原型）
