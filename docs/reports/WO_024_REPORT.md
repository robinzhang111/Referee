# WO-024 交付报告

## 变更文件

- `scripts/tune_whistle_threshold.py` 一次全媒体 ONNX 扫描缓存概率时间序列。默认评估 84 组参数，按 F1、FP/h、平均绝对误差排序，输出前 5 组及可直接传给 benchmark_whistle.py 的参数 JSON。
- `scripts/e2e_smoke.py` 保留原有 8 项并增加 5 项，覆盖默认按需上传与定向搜哨、选中哨声双向定界与 SSE 截片、原地重切保留复盘和修订、批量复盘与教学 ZIP、存储与孤儿体检及模型清单。
- `tests/test_tune_and_e2e_v2.py` 验证单次前向和 84 组参数评分、最优 F1=1.0 与 FP/h=0.0、压缩后的曲线与完整曲线在合并和尾帧场景中的评分一致性、CLI 帮助、报告文件和独立服务清理。
- `docs/reports/WO_024_REPORT.md` 记录本次验证结果。

## 执行与结果

- Windows 项目 venv，CPython 3.14.3，pytest 9.2.0。
- 在 backend 执行 .venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider ..\tests\test_tune_and_e2e_v2.py，通过 4 项。
- 在 backend 执行全量 `.venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider`，实际收集 491 项，488 项通过、3 项失败、零跳过，另有 167 个子测试通过和 1 条 Starlette 弃用警告。下列 3 项单独重跑均复现。
- 在项目根目录执行 backend\.venv\Scripts\python.exe -B scripts\e2e_smoke.py，通过全部 13 项。隔离 Uvicorn 退出码为 0，临时目录已清理。
- 用 5 秒合成 WAV 调用调优 CLI，两套已安装权重均完成 1 次全媒体扫描与 84 组评分。frame_mn10 采集 125 个概率点、网格耗时 0.84 ms，CED-Tiny 采集 13 个概率点、网格耗时 0.86 ms。两套权重在这段合成音上的最高 F1 均为 0.0。

## 实现边界与遗留项

- 长媒体的一次扫描沿用检测器自身的分块或滑窗推理。调优通过私有检测器副本截取解码前曲线，依赖当前 _scan 与滞回解码器的调用约定。网格计时从曲线捕获后开始。
- E2E JSON 的 `checks` 保留原有 8 项，新增 5 项使用 `checks_v2`。E2E 使用现有 SPA 构建产物、合成媒体与隔离空模型目录。真实比赛的阈值效果需用对应录像与标注评估。
- `test_schema_and_seed.py::test_alembic_empty_database_upgrade` 与 `test_targeted_search_and_end_api.py::test_upgrade_existing_database_preserves_clip_links_and_validates_end_source` 对 `upgrade head` 仍断言 `0002`，当前 Alembic head 为 WO-022 的 `0003`。
- `test_schema_and_seed.py::test_restart_preserves_seed_and_user_data` 在首个 TestClient 持有同一数据目录锁时启动第二个，触发 WO-022 单实例保护的 `InstanceAlreadyRunning`。三个失败涉及的迁移、启动逻辑和旧测试均在 WO-024 独占写入边界之外，全量验收待总控协调后复跑。
