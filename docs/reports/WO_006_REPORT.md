# WO-006 交付报告

## ① 改动 / 新增文件

- `.gitignore`：忽略 `models/`、`*.onnx`。
- `backend/pyproject.toml`：新增 `onnx = ["onnxruntime", "numpy"]` 可选依赖组。
- `backend/app/detectors/onnx_audio.py`：FFmpeg float32 单声道流、重叠分块、NumPy STFT / HTK Log-Mel、滞回解码。
- `backend/app/detectors/whistle_onnx.py`：元数据校验、模型查找、SHA-256、CPU ORT 推理及两个预设。
- `backend/app/detectors/registry.py`、`__init__.py`：注册并导出两个预设及公共模型规格。
- `scripts/prepare_whistle_onnx.py`：`inspect`、`verify-presets`、`export-guide`。
- `scripts/onnx_whistle_worker.py`：标准 UTF-8 JSON 子进程协议入口。
- `tests/test_whistle_onnx.py`：51 项离线测试，临时媒体、权重和元数据均使用 `tmp_path`。
- `tests/test_detectors.py`：仅同步默认注册表名称断言。
- `docs/reports/WO_006_REPORT.md`：本报告。

未修改 `frontend/`、`backend/app/db/`、`backend/app/api/`、`backend/app/media/`、旧库迁移脚本、旧目录及规划文档。

## ② 实际执行的 Python / 命令与结果

解释器：`D:\My_project\裁判员数据库\referee-review-v2\backend\.venv\Scripts\python.exe`，CPython **3.14.3 / Windows AMD64**。

### 安装与导入

在项目根执行：

```powershell
& backend/.venv/Scripts/python.exe -m pip install onnxruntime numpy --retries 0 --timeout 30
& backend/.venv/Scripts/python.exe -B -c "import onnxruntime, numpy; print(onnxruntime.__version__, onnxruntime.get_available_providers()); print(numpy.__version__)"
```

成功安装并导入 `onnxruntime 1.32.0`、`numpy 2.5.5`，均为 `cp314-win_amd64` wheel；新增传递依赖 `flatbuffers 25.12.19`、`protobuf 7.36.2`，CPU provider 可用。采用工单路径 1，未降级解释器或创建额外推理环境；仍交付 worker，供后续隔离部署使用。

初次沙箱安装被网络权限阻止；允许网络访问后安装成功。没有据此误判为缺少 Python 3.14 wheel。

### pip check

在 `backend` 执行：

```powershell
& ./.venv/Scripts/python.exe -m pip check
```

退出码 **0**：`No broken requirements found.`

### pytest

在 `backend` 执行：

```powershell
& ./.venv/Scripts/python.exe -B -m pytest -v
```

最终结果：**328 passed，167 subtests passed，0 failed，0 skipped，77.66s**。仅 1 条既有 Starlette/httpx 弃用警告。Windows 沙箱阻止 asyncio 的本地 socketpair，因此完整 API 回归在允许本地套接字的执行环境运行，数据库和文件仍由测试临时目录隔离。

新增测试覆盖两种采样率 / Mel 维数、3.2kHz 哨音能量、滞回抗抖 / 合并 / 时长 / 尾部、BTC / BCT 重叠拼接、BC 短窗、waveform 与四种频谱布局、缺依赖 / 缺权重启动和 `/api/detectors`、fallback 管线、按注册名称横评及异常输出。

在 `tmp_path` 使用标准库生成合法 ONNX Identity 图（IR 8 / opset 13），真实 `ort.InferenceSession` 完成 FFmpeg 解码到候选输出；真实图还通过 inspect / sidecar 写入和 `SubprocessWhistleDetector` worker 往返。测试没有下载权重，也没有增加 `onnx` / PyTorch 导出依赖。

### CLI

在项目根执行：

```powershell
& backend/.venv/Scripts/python.exe -B scripts/prepare_whistle_onnx.py verify-presets
& backend/.venv/Scripts/python.exe -B scripts/prepare_whistle_onnx.py export-guide
```

均退出 **0**。当前两个真实权重均为 `MISSING`，未被表述为已验证。`verify-presets` 输出模型目录与三方横评命令；非法元数据 / 不匹配 SHA-256 报错退出 2。

## ③ 契约差异 / 已知边界与后续操作

无表名、枚举、API、检测器名称或版本变更。`onnx_frame_mn10` / `onnx_ced_tiny` 均为 `whistle / 1.0.0`；缺少可选依赖及权重不影响导入和注册查询。

- 默认规格遵循 WO-006。支持单个 float32 输入、batch 1、CPU 推理；waveform 为 `[B,N]`，Log-Mel 为 B1FT / BFT / BTF / B1TF，输出支持 BTC / BCT / BC。多输出图可由 sidecar 的可选 `output_name` 选择分类输出；inspect 同时记录输入 / 输出名称。
- NumPy 前端明确采用居中零填充、周期 Hann、功率谱、未归一化 HTK 三角滤波器和 `ln(max(mel,1e-10))`。仅匹配采样率和 Mel 数量不能证明与训练前端一致；不同的预加重、窗 / Mel 归一化等应在导出图中对齐，或将完整原训练前端封装成 waveform 图。inspect 不能凭形状判定激活函数、类别顺序或帧时序。
- 帧级时间为分块起点加 `i * frame_step_sec`；该值为 null 时按填充块时长 / 输出帧数推算，正式模型须核验。重叠区按中点分配归属、丢弃外侧帧，尾块补零但丢弃越出真实音频的输出。只保留单块 PCM / 特征，跨块累计的是时间与概率序列。
- BC 按短窗有效音频的中点赋时，末个分数延续至媒体结束。`whistle_time_sec` 为滞回段起点，因此 BC 起点受窗口中点及步长影响，不代表精确声学起始帧。
- 先合并再按持续时间过滤；置信度为段内最大概率，`mean_prob` 为合并区间内样本概率算术均值，包含合并间隙。证据含工单要求的全部字段；路径仅记录文件名，SHA-256 实算并校验非空 sidecar 哈希。未声称概率经过校准。
- `params` 中显式类别索引优先于 sidecar。现有 benchmark / 子进程适配器会合并默认参数；若真实模型类别顺序改变，调用时也应通过 `target_class_indices` 显式传入对应索引。
- worker 接受一个请求对象，stdout 仅输出候选 JSON 列表，stderr 输出失败原因，失败退出 1。命令为 `<推理环境python> scripts/onnx_whistle_worker.py --detector onnx_ced_tiny`，另一预设可同样选择。
- 导出说明参考 [EfficientAT 官方仓库](https://github.com/fschmid56/EfficientAT) 和 [CED 官方导出脚本](https://github.com/RicherMans/CED/blob/main/export_onnx.py)。本工单未执行真实模型导出。

后续放入真实权重的 **3 步**（以下命令均从项目根执行）：

1. 放置经过授权并完成前端对齐的 `models/frame_mn10.onnx`、`models/ced_tiny.onnx`；也可用 `REFEREE_MODELS_DIR` 或 `params.model_path` 指定。固定输入长度须匹配 `chunk_sec` / `window_sec`。
2. 生成并人工核对 sidecar，再检查两套预设：

   ```powershell
   & backend/.venv/Scripts/python.exe -B scripts/prepare_whistle_onnx.py inspect --model models/frame_mn10.onnx --preset onnx_frame_mn10 --write-meta
   & backend/.venv/Scripts/python.exe -B scripts/prepare_whistle_onnx.py inspect --model models/ced_tiny.onnx --preset onnx_ced_tiny --write-meta
   & backend/.venv/Scripts/python.exe -B scripts/prepare_whistle_onnx.py verify-presets
   ```

   必须核对 frontend / layout / logits 或概率 / 帧步长 / 零起始类别索引，不能把 inspect 生成的预设视为训练配置已验证。
3. 使用相同真实篮球录像和人工标注做三方横评，或在工作台选择注册模型运行：

   ```powershell
   & backend/.venv/Scripts/python.exe -B scripts/benchmark_whistle.py --media "<录像路径>" --ground-truth "<标注JSON路径>" --detectors baseline_narrowband onnx_frame_mn10 onnx_ced_tiny --output-md benchmark.md --output-json benchmark.json
   ```

## ④ 遗留阻塞项

代码交付及自动化验收无阻塞。尚未提供两套真实 `.onnx` 权重，未验证其前处理数值一致性、真实篮球哨声准确率、长录像 CPU 延迟 / 内存，也未进行 Web 浏览器实操。真实模型选优与 M2 放行交由 `[Gemini] 04 | 性价比模型选型与M2验收`。
