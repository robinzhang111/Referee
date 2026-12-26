# GRD-WO-002 交付报告

分支 `feat/hardcore-grounding`，窗口 GRD-02。**本批数据上 AGC 单独使用表现最好**。9 个工况汇总后，AGC 比原始输入多命中 11 次、少误报 4 次。叠加去混响相对原始输入多命中 1 次、少误报 3 次，相比单独 AGC 少命中 10 次。

## 1. 文件与实现

- `edge/cpp/src/dsp/fft512.hpp`、`fft512.cpp` 新增 512 点实数正逆变换，复用位反转表和旋转因子，使用栈上固定数组。原 Power 函数逐行保留。
- `edge/cpp/include/edge/audio_frontend.hpp`、`edge/cpp/src/dsp/audio_frontend.cpp` 移除脉冲探测、三角表和冗余缓冲。每个去混响 hop 调用一次 ForwardReal 和一次 InverseReal。
- `edge/python_eval/audio_frontend.py` 同步 Python 参考实现和 Golden 导出。两端冻结高通 250 Hz、增益上限 4 倍、目标 RMS 0.1、攻击/释放 20/200 ms、γ=0.88、β=0.03、增益下限 0.35。每帧先读 5×257 个 float32 环形缓冲中的第 t−5 帧功率，按工单递推尾音，再写入本帧功率。50 ms 是功率估计的保护间隔，波形重叠相加延迟仍为 352 个采样点（22 ms）。
- `edge/python_eval/rir_ablation.py` 增加本地原片筛选、交叉相关去重、同场环境声选取、DRR 参数和锚点明细。三档共用同一混合输入。
- `edge/python_eval/tests/test_audio_frontend_ablation.py` 验证前 5 帧保护、第 6 帧开始衰减、重复导出筛除、噪声窗口和 Golden 参数。
- `docs/features/hardcore-grounding/reports/GRD_WO_002_REPORT.md` 为本报告。Golden 由 CMake 在临时构建目录生成。

## 2. 实测与复现

### DSP 验收

Windows HOST Release，MinGW，项目虚拟环境。CTest **25/25**，Python **25/25**。每档比对 1,000 帧、160,000 个 float32 样本。

| 测试 | 最大绝对误差 | 结果 |
|---|---:|---|
| AudioFrontend.AgcGolden | 5.96046e-08 | 通过 |
| AudioFrontend.DereverbGolden | 1.19209e-07 | 通过 |
| Mel.Golden | 2.38419e-07 | 通过，流式与离线差值 0 |

`git diff` 显示 fft512.cpp 仅在 Power 结束后追加代码。两个目标文件的 `nm -Cu` 均无 operator new、malloc、calloc、realloc 引用。音频前端对象只引用正逆变换，已去除对 Power 的调用。

### 实际命令

仓库根目录执行，使用本机既有 GoogleTest 和 ONNX Runtime。构建目录下的 `frontend_golden/frontend_golden.json` 记录参数，`real/ablation_report.json` 含原片时间、背景文件与起点、概率和逐组 TP/FP/FN。

```powershell
$cl='C:/Program Files/JetBrains/CLion 2026.1/bin'
$env:Path="$cl/mingw/bin;$cl/cmake/win/x64/bin;$cl/ninja/win/x64;$env:Path"
$stage="$env:USERPROFILE/AppData/Local/Temp/edge02-host-1225"
$b="$env:USERPROFILE/AppData/Local/Temp/grd02-fft"
cmake -S edge/cpp -B "$b/build" -G Ninja -DBUILD_TARGET=HOST -DCMAKE_BUILD_TYPE=Release "-DEDGE_GTEST_DIR=$stage/googletest-1.15.2" "-DEDGE_ONNXRUNTIME_ROOT=$stage" "-DPython3_EXECUTABLE=$pwd/backend/.venv/Scripts/python.exe"
cmake --build "$b/build" -j 6
& "$b/build/edge_tests.exe" --gtest_filter=AudioFrontend.*Golden:Mel.Golden
ctest --test-dir "$b/build" --output-on-failure
nm -Cu "$b/build/CMakeFiles/edge_audio_core.dir/src/dsp/audio_frontend.cpp.obj" "$b/build/CMakeFiles/edge_audio_core.dir/src/dsp/fft512.cpp.obj"
$env:OPENBLAS_NUM_THREADS='1'
backend/.venv/Scripts/python.exe -B -m pytest -q -p no:cacheprovider edge/python_eval/tests --tb=short
backend/.venv/Scripts/python.exe -B -m edge.python_eval.rir_ablation --auto-discover-local-matches --drr -6 --rt60 0.6 1.0 1.4 --snr -5 0 5 --seed 42 --output-dir "$b/real"
git diff --check -- edge/cpp edge/python_eval
```

### 实拍样本与噪声

只读扫描比赛数据下的 9 个 MP4。原片按 16 kHz 单声道解码，使用 `frame_mn10_mel.onnx` CPU 推理，未加扰原片迟滞阈值 0.5/0.25。接受峰值 ≥0.65 且中心 0.5 s 的 2.5–4.3 kHz 最大谱幅达到全频最大谱幅一半的事件。对峰值前后各 0.5 s 做归一化互相关，最大绝对值超过 0.5 去重。排除 WCBA 片段 001 与视频 1 的重复哨，以及冠军杯 010 开头与 009 的同一哨。

每个锚点取前后各 2 s，共 12 个片段、48 s。下表位置单位为秒。环境声来自同场非静音 4 s 窗口，窗口内原片模型最高概率 <0.1，实际选中窗口最高为 0.0667。冠军杯重复使用片段 009 的三个低概率窗口。

| 比赛与文件 | 峰值位置（概率） | 环境声文件及起点 |
|---|---|---|
| WCBA 山西 VS 山东 视频 1 | 3.68 (0.7214)、21.24 (0.9240) | 视频 1，16、28 |
| WCBA 山西 VS 山东 视频 2 | 18.16 (0.8350)、28.56 (0.8074)、41.20 (0.6830)、58.48 (0.8025) | 视频 2，0、4、20、24 |
| 北京四中 VS 清华附中 005 / 008 / 009 | 12.16 (0.8753)、12.24 (0.9084)、12.56 (0.9444) | 009，0、4、16 |
| 北京四中 VS 清华附中 010 / 011 / 012 | 12.32 (0.9515)、12.36 (0.6692)、12.84 (0.9758) | 009，0、4、16 |

### 参数对比

DRR −6 dB、SNR 0 dB、RT60 0.6 和 1.4 s 合并，固定 24 次参考事件。下表为 TP / FP。先比较低切与增益组合，再比较谱减强度。

| 高通 / 增益上限 | β | AGC | AGC + 去混响 |
|---|---:|---:|---:|
| 1500 Hz / 12× | 0.65 | 9 / 3 | 0 / 0 |
| 300 Hz / 5× | 0.65 | 14 / 5 | 2 / 0 |
| 400 Hz / 6× | 0.05 | 14 / 5 | 13 / 5 |
| 300 Hz / 4× | 0.05 | 16 / 5 | 12 / 5 |
| 250 Hz / 4× | 0.05 | 16 / 5 | 12 / 5 |
| 250 Hz / 4× | 0.03 | 16 / 5 | 13 / 5 |

低切 250 Hz、上限 4× 在调参子集与 300 Hz、4× 的 AGC 持平。按低切保留更多中频的原则选 250 Hz。在完整九工况上，250 Hz、4× 下 β=0.02、0.03、0.05 对应去混响 TP/FP 为 60/23、60/22、58/22。选择 β=0.03。

### 全部工况

原片和同场噪声来自真实录像。模拟 RIR 采用 DRR −6 dB、seed 42，按锚点起 250 ms 的信号 RMS 与整段背景 RMS 配噪。解码阈值 0.5/0.25，匹配容差 ±250 ms，逐段一对一匹配。各格依次为 **Recall / FA/h / F1**。汇总行按累计 TP、FP、FN 与 432 s 暴露时间计算。

| RT60 (s) | SNR (dB) | none | agc | agc_dereverb |
|---:|---:|---:|---:|---:|
| 0.6 | -5 | 0.5000 / 150 / 0.6000 | 0.5833 / 150 / 0.6667 | 0.5000 / 150 / 0.6000 |
| 0.6 | 0 | 0.5000 / 225 / 0.5714 | 0.6667 / 150 / 0.7273 | 0.5833 / 150 / 0.6667 |
| 0.6 | 5 | 0.6667 / 150 / 0.7273 | 0.6667 / 225 / 0.6957 | 0.5833 / 150 / 0.6667 |
| 1.0 | -5 | 0.5000 / 225 / 0.5714 | 0.5833 / 150 / 0.6667 | 0.5000 / 150 / 0.6000 |
| 1.0 | 0 | 0.5000 / 225 / 0.5714 | 0.6667 / 150 / 0.7273 | 0.5000 / 225 / 0.5714 |
| 1.0 | 5 | 0.5833 / 225 / 0.6364 | 0.7500 / 150 / 0.7826 | 0.6667 / 225 / 0.6957 |
| 1.4 | -5 | 0.5000 / 225 / 0.5714 | 0.5000 / 225 / 0.5714 | 0.5000 / 150 / 0.6000 |
| 1.4 | 0 | 0.5833 / 225 / 0.6364 | 0.6667 / 225 / 0.6957 | 0.5000 / 225 / 0.5714 |
| 1.4 | 5 | 0.5833 / 225 / 0.6364 | 0.7500 / 150 / 0.7826 | 0.6667 / 225 / 0.6957 |
| **汇总** | **9 组** | **0.5463 / 208.33 / 0.6146** | **0.6481 / 175.00 / 0.7035** | **0.5556 / 183.33 / 0.6316** |

三档累计 TP/FP/FN 分别为 59/25/49、70/21/38、60/22/48。AGC 在 9 组中的 7 组提升 F1，1 组持平，0.6 s、+5 dB 多 1 次误报。AGC 加去混响相对原始输入 5 组提升、2 组持平、2 组下降。去混响在 1.4 s、−5 dB 相比单独 AGC 少 1 次误报且召回持平，整体仍以单独 AGC 结果最佳。

## 3. 工单差异与边界

12 个模型参考锚点中 9 个达到示例阈值 0.75，另 3 个为 0.7214、0.6830、0.6692，均通过额外频谱条件。用 5 s 重叠窗口复查原片，12 处在 ±250 ms 内均再次达到 0.65。未做逐声人工标注，参考和评估使用同一检测器。参数比较与结果表复用了这些样本，数据属于开发集。9 个工况重复使用 12 个事件，去重锚点数为 12。每格 48 s 中多一次未匹配预测就会增加 75 FA/h，该值只描述哨声附近短窗。无哨背景按模型低概率筛选。强混响由模拟 RIR 施加到原本已有场馆声学特征的录像上。

## 4. 遗留阻塞项

工程验收无阻塞。若验收要求每声原片峰值均 ≥0.75，当前严格子集还差 1 声。独立比赛的人工标注与长时误报率仍待验证。
