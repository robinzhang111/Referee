# WO-029 交付报告

## 1. 新增文件

- `scripts/build_portable_windows.py` 提供完整包、增量更新、ZIP、预演和构建后自检。
- `scripts/doctor_portable.py` 核验便携环境并供两个 .cmd 调用。
- `tests/test_portable_bundle.py` 增加 5 项临时夹具测试，覆盖预演、增量 ZIP、隐私隔离、中文空格路径、自检、坏模型及失败时不发布。
- `docs/PORTABLE_RELEASE.md` 说明构建、分发、使用与升级。
- `docs/reports/WO_029_REPORT.md` 为本报告。

## 2. 实际命令与结果

使用 `backend\.venv\Scripts\python.exe`（Python 3.14.3，Windows AMD64）。在 `backend/` 执行：

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider ..\tests tests
```

`pip check` 返回 `No broken requirements found.`。全量 **546 项测试和 167 个子测试通过，零失败、零跳过**，耗时 176.61 秒。有 1 条既有 Starlette TestClient/httpx 弃用警告。以 `-c pyproject.toml` 单独运行新增测试，5 项全部通过。

使用 Python 临时目录验证程序从项目根目录调用以下命令。实际路径包含中文和空格。

```powershell
& 'backend\.venv\Scripts\python.exe' -B -X utf8 scripts/build_portable_windows.py --output-dir $full
& "$full\runtime\python\python.exe" -I -B -X utf8 "$full\app\scripts\doctor_portable.py" --bundle-root $full --smoke --json
& 'backend\.venv\Scripts\python.exe' -B -X utf8 scripts/build_portable_windows.py --output-dir $update --app-only --zip
```

- 完整目录 **456,297,471 字节**。构建自动自检与移动到最终路径后的独立自检均通过。包内 Python 3.14.3 的核心依赖可导入，FFmpeg 和 FFprobe 均为 9.0.2。两次活体检查的 `/api/health`、`/`、`/api/detectors` 均为 HTTP 200，服务正常退出。
- 增量 ZIP **32,008,353 字节**，实测 SHA-256 为 `517336fff6512a82a2f7a8cedf7a5652b18c4fe81fcbf8d6f6ce47e96f2ade38`。ZIP 自校验通过，包含修订号 0006 的迁移文件，归档内无 `runtime/` 与 `data/`。
- 完整包 `data/` 仍只含 `.gitkeep`。收录的 `frame_mn10.onnx` 与 `models/finetuned/` 中同名权重的 SHA-256 相同。完整包和增量产物已清理。显式指定项目虚拟环境的 `--python-runtime` 预演也通过，未创建输出目录。

## 3. 契约与验证边界

- 发行校验要求初始 `data/` 仅含占位文件。安装后的自检允许真实用户数据存在，活体启动使用独立临时目录。
- 增量包依赖目标机原便携运行时。升级时整目录替换 `app/`，保留 `runtime/` 与 `data/`，然后重新自检。
- 实机验证在本机 Windows 上完成。另一台未安装依赖的 Windows 10/11 机器和双击后浏览器自动开启尚未做人工验收。

## 4. 遗留阻塞项

无。M9 分发验收由总控窗口接续。
