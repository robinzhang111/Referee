# WO-033 交付报告

## 变更文件

- backend/app/detectors/whistle_cache.py 使用压缩 NPZ 保存时间、概率、时长和尾帧步长，经独立 .tmp 文件及 os.replace 原子发布。支持 REFEREE_WHISTLE_CACHE_DIR 和 REFEREE_DISABLE_WHISTLE_CACHE=1。
- backend/app/detectors/whistle_onnx.py 以媒体大小、mtime_ns、头尾采样摘要、实际模型 SHA-256、检测器、类别索引及规范化窗口生成键，并将影响曲线的前处理配置纳入键。命中直接执行滞回解码，冷扫按 CPU 数量自动选择 1–4 个 ORT 线程，显式线程数优先。
- backend/app/detectors/onnx_audio.py 批量找到缓存曲线的起止边界，沿用冷扫的合并规则和置信度计算。
- backend/app/detectors/whistle_hybrid.py 的 ONNX 分支与独立 ONNX 检测共享缓存。窄带分支仍按当前灵敏度重新扫描。
- backend/tests/test_whistle_cache.py 覆盖免解码和推理、曲线复用、键失效、损坏恢复、禁用开关、滞回边界和 CPU 线程数。

## 本机测速

使用本机正式微调版 frame_mn10 和 WCBA 山西 VS 山东视频 2（74.267 秒）。os.cpu_count() 返回 14，ORT 自动选择 4 线程。录像只读，缓存放在临时目录。每档命中重复 5 次，计时包含档位解析和模型摘要核验。空缓存首次 balanced 为 **842.08 ms**，生成 19,133 字节的曲线文件。

| ONNX 档位 | 禁用缓存（ms） | 命中中位数（ms） | 命中最大值（ms） | 候选（秒） |
| --- | ---: | ---: | ---: | --- |
| conservative | 628.29 | 13.55 | 25.27 | 17.96、28.40、41.16、58.32 |
| balanced | 580.18 | 12.76 | 13.92 | 17.92、28.36、41.08、58.28 |
| sensitive | 618.60 | 13.30 | 13.90 | 17.84、28.36、41.04、58.28 |

三档命中与禁用缓存的候选对象完全相等，包括时长、置信度和证据。融合 balanced 端到端从 4,020.68 ms 降至 3,460.43 ms，保留窄带解码与检测耗时，候选对象也完全相等。另以 135,000 点的合成 90 分钟曲线测得模型摘要、缓存读取和滞回解码合计中位数 22.98 ms，最大 32.27 ms。90 分钟结果来自合成曲线。

## 自动化验证

- 项目 venv 执行 python -m pip check，输出 No broken requirements found。
- 缓存及阈值调优专项回归通过 12 项。独立 Uvicorn 用例纳入全量回归。
- 在 backend 设置 `PYTHONUTF8=1` 与 `PYTHONDONTWRITEBYTECODE=1` 后运行 `.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider ..\tests tests`。533 项通过，167 个子测试通过，零失败、零跳过，耗时 214.08 秒。另有一条既有 Starlette 弃用告警。
