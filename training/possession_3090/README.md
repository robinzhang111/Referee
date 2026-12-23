# RTX 3090 篮球视觉训练与导出

在实验室 Linux 准备 Python 3.11、NVIDIA 驱动和独立环境。以下是 PyTorch 2.7.1 / CUDA 12.6 安装示例。按实验室驱动选择配套 wheel。 [PyTorch 官方版本表](https://pytorch.org/get-started/previous-versions/)

```bash
python3.11 -m venv .venv-3090
source .venv-3090/bin/activate
python -m pip install torch==2.7.1 torchvision==0.22.1 --index-url https://download.pytorch.org/whl/cu126
python -m pip install -r requirements-3090.txt
python -m pip check
python -c 'import torch; assert torch.cuda.is_available(); print(torch.cuda.get_device_name())'
```

从本目录运行以下命令。也可用 `POSSESSION_PYTHON` 指定解释器。准备本地 YOLO11n 或 YOLOv8n 检测权重，以及至少一张该模型能检出目标的代表性球场图片。可从模型发布方、Roboflow Universe 或 Hugging Face 获取权重。导出用 checkpoint 必须覆盖 `ball`、`player`、`referee`、`rim` 四类。公开模型的类目可能不同，缺类时需先按下面的四类数据微调。 [basketball_analysis](https://github.com/abdullahtarek/basketball_analysis) · [Roboflow sports](https://github.com/roboflow/sports) · [Hugging Face 模型目录](https://huggingface.co/models?pipeline_tag=object-detection)

## 导出

```bash
bash run_export_vision.sh --weights ./basketball.pt --sample-image ./court.jpg --output-dir ./vision_export --wo010-sidecar
```

发布 `possession_det.onnx`、`possession_det.meta.json` 和 `possession_det.export.json`。输入是固定 640×640 RGB float32 NCHW，像素值除以 255。输出是内置 NMS 后的 `[1,N,6]`，使用模型输入尺寸的像素坐标和类序 `0 ball, 1 player, 2 referee, 3 rim`。程序按 checkpoint 名称映射原类 ID。背景补位的置信度为零。导出须确认图含 `NonMaxSuppression`，并以球场图和全黑输入比较 PyTorch 与 CPU ORT。要求检测数量与类 ID 一致，坐标误差不超过 0.05 像素、置信度误差不超过 1e-4。 [Ultralytics NMSModel](https://docs.ultralytics.com/reference/engine/exporter/#ultralytics.engine.exporter.NMSModel)

需要补球时，可在同一条命令追加 WASB 导出。使用官方仓库源码、篮球 checkpoint 和三张按时间排序的连续帧。 [WASB 官方模型目录](https://github.com/nttcom/WASB-SBDT/blob/main/MODEL_ZOO.md)

```bash
bash run_export_vision.sh --weights ./basketball.pt --sample-image ./court.jpg --output-dir ./vision_export --wo010-sidecar \
  --wasb --wasb-source ./WASB-SBDT --weights ./wasb_basketball_best.pth.tar \
  --sample-image ./t0.jpg ./t1.jpg ./t2.jpg --output-dir ./vision_export
```

WASB 使用官方配置的宽 512、高 288。输入 `[1,9,H,W]` 由三帧 RGB 按时间拼接，范围 0–1。图内使用官方通道均值、标准差和 sigmoid，输出 `[1,3,H_out,W_out]` 概率热图。PyTorch 与 ORT 的最大绝对误差须不超过 1e-4。Windows 部署只需通过校验的 ONNX 和同名 sidecar。

## 按比赛切分并微调

清单为 UTF-8 CSV，路径相对清单目录。每张图对应一个标准 YOLO `class x_center y_center width height` 标签文件，坐标归一化到 0–1。负例使用空标签文件。导入前把外部类别重排到 `0 ball, 1 player, 2 referee, 3 rim`。

```csv
match_id,image_path,label_path
game01,frames/game01/001.jpg,labels/game01/001.txt
game02,frames/game02/001.jpg,labels/game02/001.txt
```

同一场的全部机位、片段和抽帧共用一个 `match_id`。工具要求至少两场，按比赛 ID 和随机种子切分，拒绝字节相同的重复图，生成 `data.yaml` 和可审计的 `split.json`。重新编码的同源帧仍需用正确比赛 ID 归组。

```bash
bash run_finetune_vision.sh --manifest ./manifest.csv --weights ./yolo11n.pt \
  --output-dir ./run_01 --sample-image ./court.jpg --epochs 30 --batch 16 --device 0 --wo010-sidecar
```

脚本生成 `dataset/`，用 Ultralytics 在 RTX 3090 上微调，并把验证选出的 `train/weights/best.pt` 自动导出为 `best.onnx` 和同名 sidecar。可提前运行 `python -B dataset_split.py --manifest ./manifest.csv --output-dir ./split_preview` 查看切分。最终进攻起点评测使用训练和验证之外的比赛。

## 回传本机与横评

将模型和同名 sidecar 复制到项目根的 `models/`。微调版可同时重命名为 `possession_det.onnx` 与 `possession_det.meta.json`，也可在横评参数中指定路径。

默认主模型 sidecar 按 WO-012 含四类与 SHA-256。现有 WO-010 主模型加载器识别四类，但拒绝未知的 `sha256` 字段，故回传时使用示例中的 `--wo010-sidecar`。SHA-256 和完整元数据保留在 `.export.json`。仅有 WO-007 的旧版本使用 `--legacy-sidecar`。WASB sidecar 始终使用完整格式。

从 Windows 项目根目录执行。JSON 标注为对象列表，每项有 `whistle_time_sec` 和 `possession_start_sec`。CSV 用同名列。人工无法定位时填 JSON `null` 或 CSV 空值。覆盖率仍计入该回合，误差只纳入人工起点明确的回合。

```powershell
& backend/.venv/Scripts/python.exe -B scripts/benchmark_possession.py --media game.mp4 --ground-truth starts.csv --detectors fallback_window video_motion_start onnx_possession_start --output-md benchmark.md --output-json benchmark.json
```

可选的 `--params-json` 接受按检测器名索引的 JSON 参数对象。用 `model_path` 指定自定义权重。缺权重会报告运行错误。回合检测完成后，只有返回有效 AI 起点才计入 AI 覆盖，其余回合按同一 pre-roll 兜底。
