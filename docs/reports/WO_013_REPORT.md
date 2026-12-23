# WO-013 交付报告

## 1. 改动文件

- `backend/app/detectors/whistle_onnx.py` 提供共享 sidecar 解析和 SHA-256 校验，记录哨声分类槽位来源。
- `backend/app/detectors/possession_onnx.py` 和 `backend/app/detectors/ball_wasb_onnx.py` 加载 WO-012 默认元信息并校验权重摘要。主插件可通过 `on_frame` 提供叠画所需的跟踪框、球队、裁判框和球框。
- `backend/app/detectors/debug_overlay.py` 和 `backend/app/detectors/__init__.py` 实现并导出 `render_possession_overlay`。
- `scripts/preview_possession_overlay.py` 提供本机模型推理及离线 JSON 两个入口。
- `tests/test_contract_alignment_and_overlay.py` 新增 sidecar、真实 ONNX Runtime、H.264 像素及 CLI 测试。
- `docs/reports/WO_013_REPORT.md` 记录交付结果。

## 2. 执行命令与测试结果

在 `backend` 下使用项目 `.venv` 的 Python 3.14.3，设置 `PYTHONDONTWRITEBYTECODE=1`。测试素材和数据库在临时目录。Windows API 测试使用本机回环。

### 专项测试

- `.\.venv\Scripts\python.exe -B -m pytest -c pyproject.toml -v -p no:cacheprovider ../tests/test_contract_alignment_and_overlay.py` 通过 8 项。
- 两种默认 sidecar 通过真实 ONNX Runtime 加载，篡改摘要时拒绝加载。6 秒合成 MP4 的框、顶部状态条和起点标记通过解码像素检查。CLI 的帮助和离线 JSON 模式通过。

### 全量回归

- `.\.venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider` 首轮为 432 项通过、3 项夹具错误。错误均发生在 `test_recut_and_zip_export.py` 创建比赛后读取 `id` 时。单独复跑该文件，3 项全部通过。
- 同一全量命令附加 `--showlocals` 复跑，435 项和 167 个子测试通过，0 失败、0 错误、0 跳过，耗时 107.15 秒。首轮夹具错误未复现。另有 1 条 Starlette 测试客户端的 `httpx` 弃用警告。

## 3. 契约与已知边界

- 三类加载器在摘要非空时于 ONNX Runtime 建立会话前验证权重。摘要值应是 64 位小写十六进制串，未提供或空串时继续兼容旧权重。视觉模型支持可选 `model_name`、`export_source` 和 `class_names`。
- 哨声分类槽位优先级为显式参数、sidecar、插件预设。日志记录所有槽位来源，单槽位证据带 `target_class_indices_source`，已知编号附约定说明；旧多槽位证据结构保留。WO-009 预训练导出用 `[396]`，原版 AudioSet 的 Whistle 用 `[402]`，微调二分类导出用 `[0]`。槽位含义以模型输出和元信息为准，勿把 Siren 当成裁判哨声。
- 叠画以素材绝对时间和 `xyxy` 像素坐标对齐。模型模式自动传递输入尺寸，离线 JSON 可提供 `trace_size`。输出为哨声前窗口的无声 H.264 MP4。画面顶部 A/B/问号代表球队或未知，白色刻度表示建议起点。
- 从项目根目录运行 `.\backend\.venv\Scripts\python.exe -B .\scripts\preview_possession_overlay.py --video match.mp4 --whistle-sec 42 --output overlay.mp4`。省略 `--model-path` 时搜索默认模型；添加 `--trace-json trace.json` 可离线绘制。

## 4. 遗留阻塞项

- 实验室导出的真实权重和真实篮球录像尚待联验。本次使用同契约的微型模型和合成视频。
