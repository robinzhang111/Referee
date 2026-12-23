# WO-009 交付报告

## ① 改动与新增文件

- `training/whistle_3090/` 内新增 README、实验室依赖清单、标注清单示例、两个 Bash 入口和仅对此目录生效的 LF 属性。
- `dataset.py` 负责读取标注、按比赛切分、FFmpeg 解码、训练抽样及标签对齐。`finetune.py` 负责单 logit 微调、验证指标、早停、最佳 checkpoint 和自动导出。`export_onnx.py` 负责两套官方权重或最佳 checkpoint 的波形 ONNX 导出及双重数值核验。
- `tests/test_whistle_training_kit.py` 和本报告。

## ② 实际执行的命令与结果

Windows 本机使用项目 `backend/.venv` 的 CPython 3.14.3 / AMD64，未安装 PyTorch。测试禁用 GPU 可见性，使用临时文件和合成音频。

### 新增离线测试

在 `backend/` 执行 `& ./.venv/Scripts/python.exe -B -m pytest -v -p no:cacheprovider -c pyproject.toml ../tests/test_whistle_training_kit.py`。**22 项通过**。覆盖同场多机位分组、单场 5 秒隔离、时间点解析、难负例、随机背景、补零掩码、FFmpeg 解码、F1/AP、类别重映射和误差门槛。四种预训练 / 微调 sidecar 均由实际 WO-006 加载器读取。三个 Python CLI 的 AST、编译和无 Torch `--help` 均通过。

### 全量 pytest

在 `backend/` 执行 `& ./.venv/Scripts/python.exe -B -m pytest -v -p no:cacheprovider`。**394 passed，167 subtests passed，0 failed，0 skipped，86.42 秒**。保留一条既有 Starlette/httpx 弃用警告。禁用缓存以遵守写入边界，API 测试使用本地套接字。

### Bash 与换行

Git Bash `bash -n` 通过两份脚本。微调脚本 `--help` 退出 0，导出脚本缺参数打印用法并退出 2。逐字节验证两份脚本为 LF，无 CR 或 BOM，且启用 `set -euo pipefail`。

## ③ 契约差异与已知边界

- WO-006 的 `load_model_spec()` 会拒绝非推理字段。为保持加载兼容，`<stem>.meta.json` 含推理规格、目标类别与模型 SHA-256。`<stem>.training.meta.json` 通过同一 SHA-256 关联训练场次、验证 F1/AP、类映射与导出误差。
- 官方 AudioSet 及 CED-Tiny 的 402 为 `Whistle`，396 为 `Siren`。工具包交换两个发布槽位，以便 WO-006 的 `[396]` 读取哨声。PretrainedSED 原生 447 类先按名称映射，未覆盖的类以 `-30` 标记。这些分数不能作为完整 527 类分类器使用。 [AudioSet 类别表](https://storage.googleapis.com/us_audioset/youtube_corpus/v1/csv/class_labels_indices.csv) · [CED-Tiny 类别配置](https://huggingface.co/mispeech/ced-tiny/blob/main/config.json) · [PretrainedSED 官方入口](https://github.com/fschmid56/PretrainedSED/blob/main/inference.py)
- 导出内置上游前端，两个模型均为 16 kHz 波形输入。MN10 使用固定 10 秒、40 ms 帧步长、BTC 输出，CED-Tiny 使用固定 2 秒、BC 输出。微调版输出单 logit，sidecar 使用 `[0]`。benchmark 或 worker 调用要显式提供 `target_class_indices: [0]`，因为现有调用器会填充预设默认值。
- 导出在发布文件前检查 CPU PyTorch 与 ONNXRuntime 所有输出的最大绝对误差严格小于 `1e-4`。另对比上游原前端和图内前端的输出，门槛为 `1e-3`。本机测试覆盖校验逻辑。验证 F1/AP 是帧级或窗口级指标。600 秒默认训练预算是软上限，素材预处理和导出另计。

## ④ 遗留阻塞项

本机工具包与离线验收已完成。当前未在实验室 RTX 3090 运行官方权重导出或真实篮球域微调，因此实测数值误差、训练耗时和同片事件级指标待 Gemini 04 验收。实验室入口和回传步骤见工具包 README。
