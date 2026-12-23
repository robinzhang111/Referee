# WO-007 交付报告

## 1. 改动文件

- `backend/app/detectors/possession_video.py`：新增 `video_motion_start`。检测哨声前的硬切与低运动后恢复，有清晰边界时给出起点，否则交由现有管线降级为 `fallback`。
- `backend/app/detectors/possession_onnx.py`：新增 `onnx_possession_start` 与控球链纯函数。通过球员框与球的位置判定接触，用空间近邻关联球员，在短暂缺球时保留匹配的控球链。
- `backend/app/detectors/registry.py`、`backend/app/detectors/__init__.py`：注册并导出两个插件。ONNX Runtime、NumPy 和权重按需加载。
- `tests/test_detectors.py`：仅同步默认注册表的排序断言。
- `tests/test_possession_detectors.py`：新增真实 FFmpeg 合成 MP4、控球轨迹、微型 ONNX、惰性加载和错误路径测试。
- `docs/reports/WO_007_REPORT.md`：本报告。

## 2. 执行命令与测试结果

在 `backend` 目录使用项目 `.venv` 的 Python 3.14.3、pytest 9.2.0、NumPy 2.5.5、ONNX Runtime 1.32.0 和本机 FFmpeg 离线运行。Windows 测试客户端需要本机回环，验证在允许回环的环境中完成。设置 `PYTHONDONTWRITEBYTECODE=1` 与 `PYTEST_ADDOPTS=-p no:cacheprovider`，避免写入仓库缓存。媒体、模型和数据库使用测试临时目录。

### 专项回归

- `.\.venv\Scripts\python.exe -B -m pytest -c pyproject.toml -v ../tests/test_possession_detectors.py ../tests/test_detectors.py`：60 项通过，另有 33 个子测试通过，0 失败、0 跳过。
- 实际编码和解码合成 MP4。4 秒硬切和约 3 秒起动均在 `< 1.0s` 容差内，连续运动在管线中降级为 `fallback`。微型 ONNX 通过真实 CPU 推理。缺权重或运行时不影响注册与 `GET /api/detectors`。

### 全量回归

- `.\.venv\Scripts\python.exe -B -m pytest -v`：372 项通过，另有 167 个子测试通过，0 失败、0 跳过，84.40 秒。
- 两次验证各有 1 条 Starlette 测试客户端关于 `httpx` 的弃用警告。

## 3. 契约与已知边界

- 源文件改动限于工单列出的七个文件。两个插件沿用 `PossessionStartDetector`、现有注册表与降级协议。
- 视觉插件从最近一次有效硬切或其后的运动恢复定位片段边界。画面差分是启发式证据，尚无真实球赛准确率结果。
- ONNX 默认查找 `models/possession_det.onnx`，支持 `model_path` 和 `REFEREE_MODELS_DIR`。输入为缩放后的 RGB `float32` NCHW，输出为 `[N,6]` 或 `[1,N,6]` 的 `xyxy_conf_cls` 像素框。`<stem>.meta.json` 可指定尺寸、类别和输出格式。原始 YOLO 检测头需先导出为上述格式。
- 控球链按单个球员的几何连续性判断。换人接触会另起一段，尚无球队身份或跨球员传球归属。临近哨声的控球证据中断或争抢比例过高时返回未知。

## 4. 遗留阻塞项

- 工单交付无阻塞。实战效果验收仍需兼容的篮球/球员 ONNX 权重及带标注的真实比赛录像。
