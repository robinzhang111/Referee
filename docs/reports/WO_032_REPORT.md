# WO-032 交付报告

## 变更文件与权重

- backend/app/detectors/whistle_onnx.py 与 whistle_hybrid.py 按实际选中权重的 sidecar 分流阈值。融合分支仅转发调用方显式给出的目标索引，否则由 ONNX 分支读取 sidecar。
- backend/app/services/analysis_service.py 按实际模型路径选择三档预设。显式参数优先。零样本保留 WO-031 的行为。
- backend/tests/test_whistle_hybrid.py 增加模型索引、默认阈值、单边门槛和服务三档测试。tests/test_whistle_onnx.py 同步桥接断言，tests/test_keyframes_and_sensitivity_api.py 隔离本机已安装权重。
- models/pretrained_backup/ 保存原零样本权重和 sidecar。models/frame_mn10.onnx 与 models/frame_mn10.meta.json 已安装微调配对文件。备份索引为 [396]，当前索引为 [0]。
- docs/reports/WO_032_REPORT.md 记录安装与验证。

## 本机只读实测

通过项目 venv 调用上线槽位的 hybrid_whistle 默认 balanced，ONNX 推理线程数为 2。匹配沿用 scripts/benchmark_whistle.py 的一对一最近匹配，时间容差为 ±0.25 秒。WCBA 视频复用对应 wcba 音轨的人工标注。五段音频的汇总已包含对应两段 WCBA 音轨，视频成绩单独列出。

| 素材 | TP | FP | FN | Recall | F1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| WCBA 视频 1 | 2 | 0 | 0 | 100% | 1.000 |
| WCBA 视频 2 | 4 | 0 | 0 | 100% | 1.000 |
| match_01 | 1 | 0 | 0 | 100% | 1.000 |
| match_02 | 1 | 0 | 0 | 100% | 1.000 |
| match_04 | 13 | 2 | 4 | 76.47% | 0.8125 |
| wcba_01 | 2 | 0 | 0 | 100% | 1.000 |
| wcba_02 | 4 | 0 | 0 | 100% | 1.000 |
| 五段音频合计 | 21 | 2 | 4 | 84.00% | 0.875 |

视频 1 命中 3.488、21.024 秒。视频 2 命中 17.952、28.576、41.072、58.304 秒。match_04 在 101.600、183.184 秒出现未匹配候选，150.000、182.000、217.000、320.672 秒的标注未匹配。84% 为本机按上线默认参数和上述容差复测所得。

## 验证

- 在项目根目录运行 backend\.venv\Scripts\python.exe -B scripts/prepare_whistle_onnx.py verify-presets，frame_mn10 和 ced_tiny 的元数据及摘要均通过。当前 frame_mn10 SHA-256 为 84aa81cdb08f5cade5c0399c35ffdbc88abd9c5598685b9badc1bb48b2fce076。
- 运行项目 venv 的 python -m pip check，输出 No broken requirements found。
- 在 backend 设置 `PYTHONUTF8=1` 和 `PYTHONDONTWRITEBYTECODE=1`，运行 `.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider ..\tests tests`。524 项通过，167 个子测试通过，零失败、零跳过，另有 1 条 Starlette 弃用警告。
