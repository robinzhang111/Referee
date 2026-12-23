# WO-015 交付报告

## ① 新增文件

- scripts/sync_3090_bundle.py 提供 pack-training 和 install-models，输出双训练包和模型校验汇总。
- scripts/e2e_smoke.py 启动隔离的真实 Uvicorn 服务，运行完整 HTTP/SSE 复盘流程，最后输出 JSON。
- tests/test_ops_and_e2e.py 覆盖 ZIP、模型校验、回滚与独立进程冒烟。
- docs/reports/WO_015_REPORT.md 本报告。

## ② 实际命令与结果

使用项目虚拟环境的 Windows CPython 3.14.3。测试不依赖 GPU 或外网。

### 新增测试

在 backend 运行 `& ./.venv/Scripts/python.exe -B -m pytest -v -p no:cacheprovider -c pyproject.toml ../tests/test_ops_and_e2e.py`。**7 项通过**。ZIP 条目为两套训练源码，四份 Bash 与原始字节一致且为 LF。微型 ONNX 经真实 CPU ORT 加载并执行 Identity，覆盖 dry-run 零写入、批量替换、坏哈希、坏图、缺 sidecar 和发布失败后的回滚。

### 全量 pytest

在 backend 运行 `& ./.venv/Scripts/python.exe -B -m pytest -v -p no:cacheprovider`。**435 项测试、167 项子测试通过，零失败、零跳过，耗时 114.33 秒**。仅有既有 Starlette/httpx 弃用警告。

### 独立 Uvicorn 冒烟

从项目根运行 `& backend/.venv/Scripts/python.exe -B scripts/e2e_smoke.py`，退出 **0**。Uvicorn 监听操作系统分配的回环端口。真实 HTTP 验证了已构建 SPA 及资产、健康与检测配置、带三名裁判的比赛、带 4 秒镜头切换的 10 秒上传、SSE 终态、两条检测事件及两个 Range 可播片段、JPEG 缩略图、内置 18+11 标签、复盘留痕、检索、统计、CSV 和 SQLite 在线备份。两次哨声为 **1.984 秒**和 **6.480 秒**。首回合使用兜底，第二回合在 4 秒切镜附近得到视觉起点。Uvicorn 子进程退出 **0**，测试核实端口关闭与临时目录清理。

## ③ 契约差异与已知边界

- 模型批次先在独立暂存目录验证，再于目标同一文件系统发布。首次安装以目录重命名发布。更新已有目录使用两次重命名，发布失败时恢复旧目录，其他已有文件随新目录保留。更新期间路径可能短暂不可见，更新时建议停服务。
- `possession_det.meta.json` 的 `sha256` 在回传校验时使用。当前 WO-010 主模型加载器拒绝额外的 `sha256` 字段，因此安装副本省略该字段。源文件保留完整元数据，CLI 汇总打印哈希。ORT 检查验证自包含图可加载，实际模型精度与张量语义需通过横评验收。
- 首次实跑观察到 Windows 工作线程首次加载 NumPy 扩展卡住。冒烟子进程在启动服务前从主线程加载 NumPy，随后仍使用真实视觉检测器和原 API 流程。SPA 使用现有 `frontend/dist`，验证 HTTP 资源和深链路由。

## ④ 遗留阻塞项

本机冒烟和工具交付无阻塞。实验室回传的真实权重尚未用于本轮安装或正式比赛横评。
