# RTX 3090 哨声导出与篮球域微调

把整个工具包复制到实验室 Linux。准备 Python 3.11、FFmpeg、Git、NVIDIA 驱动和 24 GB 的 RTX 3090。训练环境独立于 Windows 后端。以下以 PyTorch 2.7.1 / CUDA 12.6 为安装示例，若驱动支持情况不同，请选用匹配的官方 wheel 组合。 [PyTorch 安装版本表](https://pytorch.org/get-started/previous-versions/)

```bash
python3.11 -m venv .venv-3090
source .venv-3090/bin/activate
python -m pip install torch==2.7.1 torchvision==0.22.1 torchaudio==2.7.1 --index-url https://download.pytorch.org/whl/cu126
python -m pip install -r requirements-3090.txt
python -m pip check
python -c 'import torch; assert torch.cuda.is_available(); print(torch.cuda.get_device_name())'
ffmpeg -version
```

准备 [PretrainedSED](https://github.com/fschmid56/PretrainedSED) 和 [CED](https://github.com/RicherMans/CED) 源码检出，以及官方 [frame_mn10 权重](https://github.com/fschmid56/PretrainedSED/releases/download/v0.0.1/frame_mn10_strong_1.pt)、[CED-Tiny 权重](https://zenodo.org/records/8275319)（`audiotransformer_tiny_mAP_4814.pt`）和 [AudioSet 类别表](https://storage.googleapis.com/us_audioset/youtube_corpus/v1/csv/class_labels_indices.csv)。保留两份源码的 Git commit，方便重现。导出和训练只读取显式传入的本地权重。

## 零样本导出

```bash
bash run_export_pretrained.sh \
  ./PretrainedSED ./frame_mn10_strong_1.pt \
  ./CED ./audiotransformer_tiny_mAP_4814.pt \
  ./class_labels_indices.csv ./pretrained_export
```

脚本分别启动两个 Python 进程并生成 `pretrained_export/whistle_pretrained.tar.gz`。每个 ONNX 使用 float32 波形输入并内置各自上游前端，WO-006 仅需提供 FFmpeg 解码后的波形。导出对合成哨音加噪和静音校验 PyTorch 原前端与导出前端的输出，同时要求 PyTorch 与 CPU ONNXRuntime 所有输出的最大绝对误差严格小于 `1e-4`。任何一项失败即中止该模型交付。

两套模型均使用 16 kHz。`frame_mn10` 输入 `[1,160000]`，输出 `[1,250,527]`，帧间隔 40 ms。`ced_tiny` 输入 `[1,32000]`，输出 `[1,527]`。两者输出 logits。官方 AudioSet 顺序中 `Whistle` 为 402，396 为 `Siren`。为使用 WO-006 默认参数，工具包在导出输出中交换这两个槽位。PretrainedSED 的原生 447 类先按类别名映射到输出顺序，未覆盖类别填固定低 logit `-30`。配套追溯文件含完整索引映射。

将对应模型的 `.onnx` 和同名 `.meta.json` 放到 Windows 项目的 `models/`。保持 WO-006 默认的 10 秒帧级块、2 秒短窗以及 `target_class_indices=[396]`，即可运行现有三方横评。

## 篮球域微调

复制 `manifest_example.csv` 并填入本地路径。路径相对于清单所在目录。相同比赛的所有机位和音轨必须使用同一 `match_id`，标注时间相对于各自文件起点。正例 CSV 使用 `whistle_time_sec`，难负例 CSV 使用 `hard_negative_time_sec`。两种 CSV 均接受 `time_sec`。JSON 使用时间点数组，例如 `[12.4, "01:05.2"]`，也可使用含对应字段的对象数组。无哨声材料可用空数组。难负例建议标记球鞋摩擦、尖叫和计时蜂鸣器。

```bash
bash run_finetune.sh --model frame_mn10 --source ./PretrainedSED \
  --weights ./frame_mn10_strong_1.pt --audioset-labels ./class_labels_indices.csv \
  --manifest ./matches/manifest.csv --output-dir ./run_frame_01
```

训练 CED-Tiny 时使用 `--model ced_tiny --source ./CED --weights ./audiotransformer_tiny_mAP_4814.pt`。两个脚本使用当前环境的 `python`，可用 `WHISTLE_PYTHON` 指定解释器。

- 默认按比赛 ID 做确定性随机切分。至少准备两场，优先让两边都有人工标注的哨声和背景。只有一场且只有一条时间线时，可用 `--allow-single-match-split` 进行前后段冒烟测试，窗口之间保留至少 5 秒隔离，结果仅用于同场验证。
- 标签按哨声起点对齐。MN10 从起点向后标注 0.24 秒，补零帧不计入损失或指标。CED 用窗内是否有起点作为标签。训练保留正例和显式难负例，随机背景默认最多为正窗数的两倍。验证评估完整滑窗，不做类别重采样。默认 MN10 窗移 5 秒，CED 窗移 0.5 秒。
- 默认更新单 logit 分类头。可选 `--unfreeze top` 更新最后一个骨干块，或 `--unfreeze all` 解冻全部参数。默认带正类权重的 BCE，也可用 `--loss focal`。默认按验证 F1 选 checkpoint，AP 打破平局，`--select-by ap` 可切换。F1 在 0.5 概率阈值计算。
- 默认最多 8 个 epoch、连续 3 个 epoch 无改善即停，训练阶段使用 600 秒软预算。完成当前批次和验证后停止，预处理和导出另计。素材时长和解冻范围决定实际耗时。FFmpeg 解码在系统临时目录缓存 16 kHz float32 PCM，约 230 MB/小时。

输出目录包含 `best.pt`、`metrics.json`、`.onnx`、`.meta.json` 和 `.training.meta.json`。追溯文件和指标记录训练比赛数量、验证 F1/AP、权重哈希及导出误差。WO-006 对推理 sidecar 有固定字段集合，因此使用单独的追溯 JSON。

微调版输出单 logit，推理 sidecar 为 `[0]`。在 benchmark、worker 或任何复制了预设默认参数的调用端，务必显式设置 `target_class_indices: [0]`，并设置各自的 `model_path` 指向微调版本。验证 F1/AP 是窗或帧级指标，部署选择还应依据独立比赛的事件级横评。

从 Windows 项目根目录评估微调后的 MN10，可使用以下 PowerShell 7.3+ 命令。示例假定已将微调版及其 sidecar 一起放到 `models/finetuned/`。

```powershell
$params = @{ onnx_frame_mn10 = @{ model_path = 'models/finetuned/frame_mn10.onnx'; target_class_indices = @(0) } } | ConvertTo-Json -Compress -Depth 4
& backend/.venv/Scripts/python.exe -B scripts/benchmark_whistle.py --media '<录像>' --ground-truth '<标注>' --detectors baseline_narrowband onnx_frame_mn10 --params-json $params --output-json benchmark_finetuned.json
```

可从最佳 checkpoint 重新导出。

```bash
python -B export_onnx.py --model frame_mn10 --source ./PretrainedSED \
  --checkpoint ./run_frame_01/best.pt --audioset-labels ./class_labels_indices.csv \
  --output-dir ./reexport_frame_01
```
