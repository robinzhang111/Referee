# EDGE-WO-001 交付报告

## 新增文件

- edge/python_eval/ 下的 __init__.py、mel_frontend.py、noise_mixer.py、eval_harness.py、hard_negative.py。
- 同目录 tests/ 下对应四个 test_*.py 和本报告。

## 命令与结果

分支 feat/edge-cpp-engine。仓库根目录使用 backend/.venv/Scripts/python.exe（3.14.3），NumPy 2.5.5，ORT CPU 1.32.0。

```text
backend/.venv/Scripts/python.exe -B -m pytest edge/python_eval/tests -p no:cacheprovider -q
........ [100%]
8 passed in 1.19s
```

真实 models/frame_mn10.onnx 在临时 PCM16 静音上跑完 clean 和四档 SNR 报告。合成曲线验证 19 点、最近邻一对一、误报率与工作点，独立测试回流边界与去重。用法如下，替换输入与输出路径。

```text
backend/.venv/Scripts/python.exe -m edge.python_eval.noise_mixer --audio clean.wav --noise-audio noise.wav --event-times 0.2 --output-dir mix
backend/.venv/Scripts/python.exe -m edge.python_eval.eval_harness --model-path models/frame_mn10.onnx --audio clean.wav --noise-audio noise.wav --ground-truth gt.csv --output-dir eval
backend/.venv/Scripts/python.exe -m edge.python_eval.hard_negative --report eval/report.json --audio clean.wav --output-dir hn
```

## 边界与阻塞

采用工单正式名称和 SPEC §4。report.json 的 results 按 clean、-5、0、5、10 分组。无可行点时推荐值为 null，回流默认取 best_f1。事件取峰值时间，相邻窗口各留一半重叠。切片直接取 --audio，回流加噪误报时须提供对应混音。受只读范围约束，未读取后端、训练及脚本源码，拼接与 CSV 按书面契约测试，真实训练读取与比赛集效果待总控验证。无 002 前置阻塞。
