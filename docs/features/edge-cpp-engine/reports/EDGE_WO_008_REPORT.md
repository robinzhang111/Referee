# EDGE-WO-008 真实比赛基准与 INT8 重校准

分支 `feat/edge-cpp-engine`，Windows HOST，ONNX Runtime CPU。**15 项测试全部通过，零跳过。** 真实校准将两个留出窗上的 logits MAE 降低 76.14%，最大概率绝对误差降低 48.41%。WCBA 视频 1 的唯一标注在 clean 条件下两模型均检出。限制 FA/h ≤ 2 时，四档加噪下两模型的最高 Recall 均为 0。

## 1. 新增文件

- `edge/python_eval/export_sqlite_gt.py` 只读导出标注及媒体清单。
- `edge/python_eval/real_match_benchmark.py` 切窗、量化、导出 RKNN 校准集并评测。
- `edge/python_eval/tests/test_sqlite_and_real_bench.py` 在 tmp_path 内验证只读连接、去重、路径回退、缺失媒体、临时 WAV 量化及评测。
- `docs/features/edge-cpp-engine/reports/EDGE_WO_008_REPORT.md` 本报告。

## 2. 复现与实测

在仓库根目录执行。Python 3.14.3，pytest **15 passed in 18.90s**。禁用字节码及 pytest 缓存写入。

```powershell
backend/.venv/Scripts/python.exe -B -m edge.python_eval.export_sqlite_gt --output-dir "$env:TEMP\edge05-real-bench"
backend/.venv/Scripts/python.exe -B -m edge.python_eval.real_match_benchmark --manifest "$env:TEMP\edge05-real-bench\real_match_manifest.json" --output-dir "$env:TEMP\edge05-real-bench"
backend/.venv/Scripts/python.exe -B -m pytest edge/python_eval/tests -v -p no:cacheprovider
```

### SQLite 导出

`data/app.sqlite3` 通过 `mode=ro` 打开。先查 `比赛数据/<relative_path>`，再查 `external_path`。正例包含 confirmed、clipped 及手工记录，dismissed 优先归入难负例。两类各自按时间排序去重。每条媒体均有 GT 与难负例 CSV，清单见 `real_match_manifest.json`。

|媒体|库中时长 s|正例|驳回|用途|
|---|---:|---:|---:|---|
|WCBA 山西 VS 山东 视频 1|35.033|1|0|校准、误差测量、事件评测|
|WCBA 山西 VS 山东 视频 2|74.267|0|0|校准、误差测量、背景音|
|外链录像|251.269|7|4|文件缺失，仅导出标注|
|合计 3 条，可读 2 条|360.569|8|4|可评正例 1 个，21.08 s|

### 两种 INT8 校准相对 FP32 的误差

输入 `data/edge_phase1_artifacts/frame_mn10_mel.onnx`。两组各 16 窗，均为静态 QDQ、QUInt8 激活、逐通道 QInt8 权重。合成模型与 Phase 1 的 `quant/frame_mn10_mel_int8.onnx` 字节一致。真实校准每条音轨各取 8 个 10 s 窗，含视频 1 的 16.08–26.08 s 哨声窗。误差统计拼接视频 1 的 0–10 s、视频 2 的 64.26–74.26 s，共 500 个输出帧。这两个窗与校准窗无时间重叠。

|INT8 校准|Logits MAE ↓|最大 logits 绝对误差 ↓|最大概率绝对误差 ↓|余弦相似度 ↑|
|---|---:|---:|---:|---:|
|合成|2.135037|5.705467|0.622123|0.949412|
|真实比赛|0.509458|1.765298|0.320956|0.992504|

两份 INT8 ONNX 均通过 `onnx.checker.check_model`。输出目录含 `frame_mn10_mel_int8_realcal.onnx`、`dataset.txt` 和 16 份 `calibration/*.npy`，逐项核验形状为 [1, 1, 128, 1000]。Phase 1 RKNN 导出按 dry_run 生成转换包，待 Linux Toolkit2 转换及板端验证。

### WCBA 视频 1 · FP32 与真实校准 INT8

按解码音频 35.008375 s 计时。视频 2 的 64.26–74.26 s 为另一段赛场背景，未人工逐帧核验。按正例起始 0.25 s 的 RMS 混音，seed 42。两模型共用相同波形。每档扫描 0.05 至 0.95 共 19 点，offset 为 onset 的一半，事件容差 ±0.25 s。各列独立选取最大 F1，同分取误报较少者。JSON 保留 190 个工作点和误报明细。

|SNR dB|FP32 阈值|Recall|F1|FA/h|INT8 阈值|Recall|F1|FA/h|
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|clean|0.75|1|1.000|0|0.85|1|1.000|0|
|−5|0.35|0|0.000|0|0.10|1|0.500|205.665|
|0|0.05|1|0.500|205.665|0.10|1|0.667|102.833|
|5|0.10|1|0.667|102.833|0.10|1|0.667|102.833|
|10|0.15|1|0.667|102.833|0.15|1|0.667|102.833|

## 3. 验证边界

- 事件评测覆盖整条视频 1，与校准共享部分音频和唯一正例。各档最优阈值来自同片扫描，结果只描述该片段。单次未匹配预测即折算为 102.833 FA/h，未标注哨声也会计入误报。
- −5 dB 时 INT8 命中一个正例并产生两个未匹配预测。所有加噪档约束 FA/h ≤ 2 后均无法保留正例。现有样本不足以确定部署阈值或整场误报率。

## 4. 遗留与交接

外链录像缺失使 7 个正例、4 个难负例无法参与音频评测。当前主机基准已完成，跨比赛验证仍需更多可用标注录像。

### ✅ 本窗口任务已完成 · 下一步指引

EDGE-05 交 EDGE-00 复核。仓库外产物位于 `$env:TEMP\edge05-real-bench`。先查 `real_match_benchmark.md` 的最优点，再用 `real_match_benchmark.json` 复核目标误报约束与误报时间。板端交接使用同目录的 `dataset.txt` 和 `calibration/`。
