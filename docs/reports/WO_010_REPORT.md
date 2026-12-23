# WO-010 交付报告

## 1. 改动文件

- `backend/app/detectors/tracker_bytetrack.py` 实现纯 NumPy 双阶段 IoU 关联、匀速预测和短时失踪恢复。
- `backend/app/detectors/team_classifier.py` 实现躯干 LAB 颜色采样、固定种子的双簇 K-Means 和轨迹多数投票。
- `backend/app/detectors/ball_wasb_onnx.py` 实现可选三帧 WASB 热图推理和球框映射。
- `backend/app/detectors/possession_team.py` 实现同队控球回溯、边界判定、未知降级和 `evidence.team_timeline`。
- `backend/app/detectors/possession_onnx.py` 串联主模型、WASB、追踪、分队和球权状态机。主模型按四类元数据过滤裁判，保留默认注册名称与旧控球纯函数。
- `backend/app/detectors/__init__.py` 导出新增模块的公开接口。
- `tests/test_possession_team.py` 新增 10 项离线测试。
- `docs/reports/WO_010_REPORT.md` 记录交付结果。

## 2. 执行命令与测试结果

在 `backend` 下使用项目内 Python 3.14.3 运行。设置 `PYTHONDONTWRITEBYTECODE=1` 和 `PYTEST_ADDOPTS=-p no:cacheprovider`。Windows API 测试使用本机回环，媒体、模型和数据库由测试放在临时目录。

### 专项和兼容回归

- `.\.venv\Scripts\python.exe -B -m pytest -c pyproject.toml -v ../tests/test_possession_team.py ../tests/test_possession_detectors.py ../tests/test_detectors.py` 通过 70 项，0 失败、0 跳过。
- 覆盖交叉与遮挡恢复、分队与裁判排除、4.5 秒换权后同队传球、镜头硬切、死球断层、篮筐附近重新控球和证据不足降级。微型主模型和 WASB 模型均由真实 ONNX Runtime 执行，输入帧为合成 RGB。旧专项中的真实 FFmpeg 测试一并通过。

### 全量回归

- `.\.venv\Scripts\python.exe -B -m pytest -v` 通过 404 项及 167 个子测试，0 失败、0 跳过，耗时 88.97 秒。Starlette 测试客户端发出 1 条 `httpx` 弃用警告。

## 3. 契约与已知边界

- 分队标签只在单个分析窗口内有效。颜色难分或队伍证据不足时返回未知。旧格式 sidecar 在未启用 WASB、单轨且无硬切时仍可返回 WO-007 个体控球建议，证据标记为 `legacy_single_player`，球队保持未知。
- WASB 默认查找 `models/wasb_ball.onnx`，可通过 `wasb_model_path` 指定。按主检测器采样节奏接收连续三帧 RGB，使用最后一张概率热图。缺权重时继续使用主模型，显式设置 `require_wasb=true` 时提示缺权重。
- 篮筐边界使用游离球球心进入篮筐框及随后稳定控球作为近似证据。实际进球、底线发球和球衣分队在真实录像中的准确率仍待验证。

## 4. 遗留阻塞项

- 离线交付无阻塞。实战验收需要兼容的主模型、可选 WASB 权重以及带标注的篮球比赛录像。
