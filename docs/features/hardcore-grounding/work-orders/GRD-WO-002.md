# GRD-WO-002：后期混响抑制（保护直达声）+ 多场真哨正向消融 + C++ 标准复数 FFT512/IFFT512

- **所属分支**：`feat/hardcore-grounding`
- **承接窗口**：Codex `GRD-02`
- **独占写边界**：
  - `edge/python_eval/audio_frontend.py`
  - `edge/python_eval/rir_ablation.py`
  - `edge/python_eval/tests/test_audio_frontend_ablation.py`
  - `edge/cpp/include/edge/audio_frontend.hpp`
  - `edge/cpp/src/dsp/fft512.hpp`
  - `edge/cpp/src/dsp/fft512.cpp`
  - `edge/cpp/src/dsp/audio_frontend.cpp`
  - `edge/cpp/tests/test_audio_frontend_golden.cpp`
  - `docs/features/hardcore-grounding/reports/GRD_WO_002_REPORT.md`（交付报告）
  - **严禁触碰**：`backend/`、`frontend/`、`edge/Dockerfile`、`.github/`、`edge/scripts/`、`edge/cpp/src/dsp/streaming_mel.cpp`（`Fft512::Power` 原有签名与数值行为必须 100% 保持不变！）。

---

## 1. 背景与要解决的 2 个硬伤
1. **消除 C++ 9 次功率 FFT 探测 Hack**：此前 `audio_frontend.cpp` 因 `Fft512` 只暴露 `Power()`，每帧执行了 9 次功率变换来反推复数相位与逆变换。现为 `Fft512` 增加标准复数 `Forward` 与 `Inverse`，使去混响每帧仅需 **1 次正变换 + 1 次逆变换**，依然保持零堆分配（`0 new/malloc`）与 `< 1e-4` 跨语言对齐。
2. **修复零延迟谱减抹杀哨声主瓣 + 产出多场真哨正向消融表**：此前零延迟尾音估计在 30 ms 内就追踪到哨声功率并把哨声自身压扁，且测试清单仅 1 个正例导致 Recall 全为 0。现升级为**带直达声保护延迟的后期混响抑制（Late-Reverberation Suppression）**，并用仓库 `比赛数据/` 中多段真实篮球比赛音轨（WCBA + 冠军杯，共 10+ 声真哨）产出真实有效的消融对比报告。

---

## 2. 冻结契约与实现要求

### 2.1 C++ `Fft512` 升级标准复数正逆变换（`fft512.hpp` / `fft512.cpp`）
- 保留 `void Power(const float* input, double* power) const;` 签名与实现丝毫不变（确保 `Mel.Golden` 零漂移）；
- 新增：
  - `void ForwardReal(const float* time_512, float* out_re_257, float* out_im_257) const;`
  - `void InverseReal(const float* in_re_257, const float* in_im_257, float* out_time_512) const;`（内部按共轭对称还原 512 点复数谱并执行共轭/逆蝴蝶变换除以 512，全程使用栈上定长数组，**零动态堆分配**）。
- 重构 `audio_frontend.cpp`：彻底删除 `Transform` 脉冲探测与 `cosine_`/`sine_`/`probe_` 冗余缓冲，直接调用 `fft.ForwardReal` 与 `fft.InverseReal`（每帧 1 正 + 1 逆）。

### 2.2 带直达声保护延迟的后期混响抑制（Python & C++ 1:1 因果流式对齐）
- 物理机制（Lebart / Habets 后期混响功率谱减模型）：
  - 早期反射（前 `D = 5` 帧，即 `50 ms`）保留给直达声以增强哨声信噪比，**严禁拿当前帧功率直接扣减当前帧**；
  - 维护长度为 `D = 5` 帧（`5 × 257` 个 float32 定长环形缓冲）的历史功率谱队列 `delay_ring`；
  - 当前帧第 $t$ 帧的后期混响功率估计：
    $$\hat{P}_{\text{late}}[t, k] = \gamma \cdot \hat{P}_{\text{late}}[t-1, k] + (1 - \gamma) \cdot \gamma^{D} \cdot P[t - D, k]$$
    （推荐默认参数：`D = 5`，衰减系数 $\gamma = 0.88$，过减系数 $\beta = 0.65$，谱增益下限 `floor = 0.35`，增益 $G[t,k] = \max(\text{floor}, 1 - \beta \cdot \hat{P}_{\text{late}}[t,k] / (P[t,k] + 10^{-8}))$；若你在真实比赛集上微调出更优的确定性常数，需在 Python 与 C++ 两端同步冻结并写入 `frontend_golden.json`）。
  - 同时注意 `agc` 档的高通截止频率：哨声主频在 `2500–4300 Hz`，但 `frame_mn10` 在 AudioSet/篮球微调时依赖全频带 Mel 上下文区分哨声与宽带尖叫——**验证并对比**：`agc` 是否应采用温和低切（如 `250–400 Hz` 滤除拍球/脚步低频轰鸣同时保留中频上下文，增益上限适度如 `4.0–6.0x` 防把静音底噪拉爆成误报）！通过真实比赛音轨实测选定最优参数，使 `agc` / `agc_dereverb` 在强混响或远场弱哨下相比 `none` 取得**真实可验证的正向指标优势（更高 Recall / F1 或显著更低 FA/h）**！

### 2.3 多场真实篮球比赛消融评测（`rir_ablation.py`）
- 在 `rir_ablation.py` 新增 `--auto-discover-local-matches`（或构建真实评测清单辅助函数）：
  - 若本机存在 `比赛数据/` 下的真实比赛 `.mp4`（只读，绝不修改原视频！），用干净原片在 `frame_mn10_mel.onnx` 上的高置信度（如峰值概率 `>= 0.75`）检出哨声作为干净参考锚点（覆盖 WCBA 视频 1/2 与北京四中 VS 清华附中多段实拍片段，合计 `>= 10` 声真实球场哨声，取无哨段真实球场环境音作干扰噪声）；
  - 在多组强混响（如 `RT60 = 0.6s, 1.0s, 1.4s`，远场直混比 `DRR = -6 dB` 模拟远机位弱直达声！）与多 SNR 下跑完 `none` vs `agc` vs `agc_dereverb` 三档消融对比，将**真实非零的正向消融对比表**写入 `GRD_WO_002_REPORT.md`！

---

## 3. 测试与验收标准
1. C++ GoogleTest（`ctest --output-on-failure` 全套 **25/25 passed**）：
   - `AudioFrontend.AgcGolden` 与 `AudioFrontend.DereverbGolden`（160,000 样本逐帧对比 Python Golden）最大绝对误差 **`< 1e-4`**；
   - `Mel.Golden` 既有测试保持 `< 1e-4` 零退化；
   - `nm -Cu` 检查 `audio_frontend.cpp.obj` 与 `fft512.cpp.obj` 确认**零 `new/malloc`**。
2. Python 测试：`pytest -q edge/python_eval/tests` 全部通过。
3. 真实比赛消融表：`GRD_WO_002_REPORT.md` 必须包含基于 `>= 10` 声真实球场哨声的完整 `Recall / FA/h / F1` 对比表（拒绝全 0 表，如实报告各工况数据）。
