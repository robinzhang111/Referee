# WO-031 交付报告

## 变更文件

- backend/app/detectors/onnx_audio.py、whistle_onnx.py 将 ONNX 默认起止阈值调整为 0.20 / 0.10。
- backend/app/detectors/whistle_hybrid.py 实现 ±0.50 秒一对一融合、强单边保留、窗口透传和缺权重时的窄带降级。物理分支沿用自适应音量下限。
- backend/app/detectors/registry.py 与 backend/app/services/pipeline_defaults_service.py 注册融合检测器，并在有 frame_mn10 权重时优先选择。
- backend/app/services/analysis_service.py 更新 ONNX 三档灵敏度，并为融合检测器提供独立的三档预设。融合 balanced 保持低阈值语义分支 0.10 / 0.05。conservative 为 0.20 / 0.10，sensitive 为 0.08 / 0.04。
- backend/tests/test_whistle_hybrid.py 覆盖融合、置信度边界、弱响应过滤、窗口与预设透传、降级和自动选择。tests/test_detectors.py、test_auto_pipeline_api.py、test_keyframes_and_sensitivity_api.py、test_whistle_onnx.py 同步相关契约断言。

## 本机实测

在 backend 使用项目 venv 通过只读诊断调用 HybridWhistleDetector，并经分析服务构造 balanced 参数。使用现有 frame_mn10 权重，ONNX Runtime CPU 推理线程数为 2。录像取自比赛目录的原始素材，未向 data 目录写入结果。

| 录像 | 实测候选（秒，融合置信度） | 工单参考哨声 |
| --- | --- | --- |
| WCBA 山西 VS 山东 视频 1（35.033 秒） | 3.488（0.963）、21.024（0.990） | 2/2 |
| WCBA 山西 VS 山东 视频 2（74.267 秒） | 17.952（0.986）、28.576（0.970）、41.072（0.967）、58.304（0.990） | 4/4 |

六条候选的 fusion 均为 both。视频 2 的 41.072 秒使用窄带时刻，低阈值 ONNX 在 41.080 秒也有约 0.188 的语义响应。命中数以工单列出的参考哨声为准。

## 自动化验证

- 项目 venv 执行 python -m pip check，输出 No broken requirements found。
- 在 backend 以 `PYTHONUTF8=1` 运行融合专项和两个相关回归用例，8 项通过。
- 在 backend 设置 `PYTHONUTF8=1`、`PYTHONDONTWRITEBYTECODE=1`，执行 `.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider ..\tests tests`，覆盖原测试目录和工单指定的新测试目录。519 项通过，167 个子测试通过，零失败，零跳过，耗时 157.11 秒。另有 1 条既有 Starlette 弃用警告。UTF-8 模式统一了 Windows 子进程的中文 stdin/stdout 编码。
