# 实验室哨声 ONNX 导出与安装记录

2026-12-14（北京时间）。两套官方预训练权重已完成 CPU 导出、回传和 Windows 校验安装。

## 远端导出

- 实验室为 Ubuntu 24.04 LTS x86_64，Python 3.12.3，使用 `~/referee_3090/.venv-3090`。PyTorch 2.7.1+cpu、torchvision 0.22.1+cpu、torchaudio 2.7.1+cpu、ONNX 1.17.0、ONNX Runtime 1.32.0、NumPy 1.26.4。依赖全部通过导入实测与 `pip check`。导出使用 CPUExecutionProvider。
- 远端直连官方站点和多个镜像遇到 TLS 主机名不匹配。通过本机正常 TLS 获取源码、权重和 Linux wheel，经 SFTP 中转并核对上传归档哈希，再在用户虚拟环境内离线安装。最初的 ONNX 1.19.0 与解析到的 ml_dtypes 组合无法导入，改用符合工具包要求的 ONNX 1.17.0 后通过。
- PretrainedSED 源码为 `1aa47e482f7e89904cba2338999345025d8b4e36`，CED 源码为 `4b2149dc9ba1ed25c6348083f82dba03f00a5022`。使用原 `run_export_pretrained.sh` 和官方 `frame_mn10_strong_1.pt`、`audiotransformer_tiny_mAP_4814.pt`，按官方 AudioSet 类别表将 `Whistle` 402 映射到 WO-006 槽位 396。 [PretrainedSED 发布页](https://github.com/fschmid56/PretrainedSED/releases/tag/v0.0.1) · [CED-Tiny 权重记录](https://zenodo.org/records/8275319) · [AudioSet 类别表](https://storage.googleapis.com/us_audioset/youtube_corpus/v1/csv/class_labels_indices.csv)
- 远端产物在 `~/referee_3090/training/whistle_3090/export-8330be2828/`。同目录保留安装模型、推理和训练追溯 sidecar 及 `whistle_pretrained.tar.gz`。两张图均为 opset 17，每张使用合成哨音加噪和静音两组输入校验。

| 模型 | ONNX SHA-256 | PyTorch 对 ORT 最大绝对误差 | 原生前端对图内前端最大绝对误差 |
| --- | --- | ---: | ---: |
| frame_mn10 | `408cf8e80d3a6d433c96e6086391510a6339671d60a78e081df81f7d2bb98d7e` | 2.7179718017578125e-05 | 0 |
| CED-Tiny | `98dab748b0f764413bbd89c7241d295c2f9041172b09e64288ef1d5368a12f1a` | 1.52587890625e-05 | 9.5367431640625e-06 |

## Windows 安装与 CPU 冒烟

- 回传后的哈希与远端图、推理 sidecar 和训练追溯 sidecar 一致。Windows CPython 3.14.3、ORT 1.32.0、NumPy 2.5.5 下，`install-models --dry-run` 和正式安装均通过。两个 ONNX 与对应推理 sidecar 已安装到项目默认 `models/`。`prepare_whistle_onnx.py verify-presets` 确认两个预设元数据有效。
- 用 10 秒合成 WAV、两个人工起点 2.0／6.5 秒和默认阈值运行 `benchmark_whistle.py`，退出码 0。下表耗时单次观测包含解码与模型加载。

| 检测器 | 候选数 | 命中 | 耗时 |
| --- | ---: | ---: | ---: |
| baseline_narrowband | 2 | 2/2 | 0.911 s |
| onnx_frame_mn10 | 0 | 0/2 | 0.535 s |
| onnx_ced_tiny | 0 | 0/2 | 0.596 s |

- 另用单次诊断阈值核实候选输出路径。该 WAV 上，frame_mn10 峰值概率约 0.0002821，诊断候选在 6.56 秒。CED-Tiny 峰值概率约 0.0001133，诊断候选在 7.75 秒。阈值为各自峰值的 99%，仅用于冒烟。默认参数保持不变。合成音结果不能据以判断真实比赛的准确率。
