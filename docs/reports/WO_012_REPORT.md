# WO-012 交付报告

## ① 改动与新增文件

- `training/possession_3090/` 内新增 README、实验室依赖、LF 属性、导出和微调 Bash 入口。`dataset_split.py` 负责按比赛分割和生成 YOLO 数据，`export_basketball_onnx.py` 负责 YOLO / WASB 导出和数值校验，`finetune_basketball.py` 负责四类微调和最佳 checkpoint 导出。
- `scripts/benchmark_possession.py` 提供 CSV / JSON 标注的离线起点横评，分别计算 AI 有效子集和含兜底全集的误差与命中率。
- `tests/test_possession_training_kit.py` 和本报告。

## ② 实际执行的命令与结果

使用项目 `backend/.venv` 的 Windows CPython 3.14.3。环境无 PyTorch，测试使用临时数据。

### 离线工具包测试

在 `backend` 执行 `& ./.venv/Scripts/python.exe -B -m pytest -v -p no:cacheprovider -c pyproject.toml ../tests/test_possession_training_kit.py`，**10 项通过**。

用真实 FFmpeg 生成 10 秒 MP4，4 秒处硬切。CSV 与 JSON 两种标注均完成横评，并生成 Markdown 和 JSON 报告。三条标注含一个未知起点。兜底和视频运动的全量 MAE 分别为 1.75 秒和 2.25 秒，视频运动 AI 覆盖率为 2/3。微型 ONNX 通过实际 WO-010 加载器，并验证无检测时按统一 pre-roll 兜底。

### 全量 pytest

在 `backend` 执行 `& ./.venv/Scripts/python.exe -B -m pytest -v -p no:cacheprovider`。**417 项测试、167 项子测试通过，零失败、零跳过，87.84 秒**。仅有既有 Starlette/httpx 弃用警告。

### Bash 与换行

对两份 Bash 入口执行 Git Bash `bash -n` 和 `--help`，全部退出 0。逐字节验证纯 LF、无 BOM，两份脚本都启用 `set -euo pipefail`。三个 Python 工具模块通过 AST 编译和屏蔽 Torch 等依赖的帮助测试。

## ③ 契约差异与已知边界

- 默认主模型 sidecar 生成 WO-012 所列全部字段。工作区现行 WO-010 主模型读取器支持四类但拒绝额外的 `sha256`，因此可使用 `--wo010-sidecar`，校验哈希和完整元数据仍记录于 `.export.json`。离线用实际加载器验证了此路径。仅有 WO-007 的版本可传 `--legacy-sidecar`。
- YOLO 将原类顺序映射到 `0 ball / 1 player / 2 referee / 3 rim`。发布前检查 NMS 节点，比较 PyTorch 和 CPU ORT 的有效检测数、类别与误差。WASB 使用官方三帧 HRNet 配置与图内归一化，输出 sigmoid 概率热图。 [Ultralytics NMSModel](https://docs.ultralytics.com/reference/engine/exporter/#ultralytics.engine.exporter.NMSModel) · [WASB 官方仓库](https://github.com/nttcom/WASB-SBDT)
- 覆盖率与耗时的分母是全部哨声。误差的分母是有明确人工起点的对应子集。没有可评样本时，JSON 指标为 `null`。已注册 ONNX 模型推理失败时，横评会报错退出。

## ④ 遗留阻塞项

实验室真实权重的 PyTorch/ORT 导出一致性、RTX 3090 微调和真实比赛横评仍待实跑。操作命令、兼容选项和回传步骤见工具包 README。
