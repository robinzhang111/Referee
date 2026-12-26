# EDGE-WO-002 交付报告

## 新增文件

- edge/python_eval/ 下的 export_mel_backbone.py、quantize_and_bench.py、generate_golden.py，同目录 tests/ 下三个对应 test_*.py 和本报告。
- 001 的 mel_frontend.py 在权重核对阶段修正 Kaldi 运算舍入顺序。在指定虚拟环境安装 onnx 1.24.0，pip 自动补齐 ml_dtypes 0.7.0。

## 自检与实跑

feat/edge-cpp-engine，Python 3.14.3。关闭字节码与 pytest 缓存。根目录执行，以下 $d 为 edge/python_eval/tests 下 TemporaryDirectory，回验后自动释放。

```powershell
backend/.venv/Scripts/python.exe -B -m pip install onnx
backend/.venv/Scripts/python.exe -m pytest edge/python_eval/tests
# collected 13 items
# 13 passed in 11.49s
backend/.venv/Scripts/python.exe -B -m edge.python_eval.export_mel_backbone --output-dir $d
backend/.venv/Scripts/python.exe -B -m edge.python_eval.quantize_and_bench --mel-model "$d/frame_mn10_mel.onnx" --output-dir $d --dry-run
backend/.venv/Scripts/python.exe -B -m edge.python_eval.generate_golden --mel-model "$d/frame_mn10_mel.onnx" --output-dir "$d/golden"
```

源 models/frame_mn10.onnx 与 SPEC SHA-256 一致。裁剪得到 mel float32 [1,1,128,1000] 和 logits float32 [1,250,1]。内置 Mel 滤波器最大绝对误差 0，Hann 窗 1.78813934e-7，均严格小于 1e-5。

Golden 固定 seed=42，17 个文件 SHA-256、维度和 WAV 格式回验通过。Mel 列为磁盘张量与 NumPy 重算值的误差。Logits 列对比原始波形模型与裁剪骨干，导出和回验结果一致。

|用例|Mel 最大绝对误差|Logits 最大绝对误差|
|---|---:|---:|
|silence|0|0|
|tone_3200hz_noisy|0|1.62124634e-5|
|multi_burst_snr0|0|4.76837158e-6|

ORT CPU 单线程，每个 10 秒输入预热后执行 5 次，三组场景 seed=43，平均耗时仅统计模型推理。以 FP32 纯 Mel 为误差基准。16 个合成校准窗，QDQ，激活 QUInt8、权重逐通道 QInt8。QOperator 另有真实量化与加载测试。

|模型|平均 ms|MB|logits 最大绝对误差|logits MAE|概率最大绝对误差|余弦相似度|
|---|---:|---:|---:|---:|---:|---:|
|FP32 Waveform ONNX|45.95671|12.08480|1.239777e-5|1.162847e-6|1.052709e-8|≈1|
|FP32 Pure-Mel ONNX|24.53949|11.94707|0|0|0|1|
|INT8 Pure-Mel ONNX|31.58854|3.554132|3.532939|1.234376|0.003215635|0.9928887|
|INT8 RKNN (RK3588)|待测|待测|—|—|—|—|

## 差异和阻塞

- 按 SPEC §4.3 与工单生成 manifest.json、mel_filterbank.f32、hann_window.f32 与 cases 下的 pcm.wav、pcm/mel/logits/probs.f32。以 pcm.f32 做浮点参考。模型、校准集和 Golden 均在临时目录实跑。
- ORT 提示建议量化预处理。通过内存 ModelProto 规避 Windows 中文路径中间文件读取错误。INT8 体积下降约 70%，本次 CPU 推理慢于 FP32 纯 Mel。合成数据仅验证数值与性能，真实标注集 Recall、F1、FA/h 待测。附加 --audio 和 --ground-truth 可对三模型按固定阈值 0.5 评测。
- Windows --dry-run 仅控制 RKNN。已生成并验证 dataset.txt、16 个 NPY、rknn_export_config.json、rknn_export_plan.json 和 convert_to_rknn.py。状态 pending_linux_rknn_toolkit2。Linux x86_64 转换及板端性能待验。

## ✅ 本窗口任务已完成 · 下一步指引

EDGE-00 复跑上列命令保留输出目录，交给 Phase 2 以 FP32 和 Golden 建立 C++ 对齐基准。将量化目录整体复制到 Linux x86_64 的 RKNN Toolkit2 环境执行 convert_to_rknn.py。
