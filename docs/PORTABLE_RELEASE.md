# Windows 便携发行

使用项目后端的 Python 3.11+ 虚拟环境。构建前准备前端的 `frontend/dist/`、后端依赖（含 NumPy 和 ONNX Runtime），以及 Windows FFmpeg 与 FFprobe。安装包的架构随选用的 Python 和原生组件而定。

```powershell
$out = Join-Path $env:TEMP '临场 便携版'
& 'backend\.venv\Scripts\python.exe' -B scripts/build_portable_windows.py --output-dir $out --dry-run
& 'backend\.venv\Scripts\python.exe' -B scripts/build_portable_windows.py --output-dir $out --zip
```

- 默认收集当前环境的 Python 基础安装和依赖。可用 `--python-runtime` 指定 Windows 嵌入版 Python 或虚拟环境根目录。原生依赖须与运行时架构及 Python 小版本匹配。
- 可用 `--ffmpeg-dir` 指定包含 `ffmpeg.exe` 和 `ffprobe.exe` 的目录。使用带齐依赖的 Windows 构建。
- 默认复制 `models/` 顶层当前启用的 ONNX 及对应元数据。可用 `--no-models` 省略权重，基础检测器与 Python 核心依赖仍随包提供。
- 完整包默认运行活体自检，通过后才发布输出。`--skip-verify` 保留结构和模型摘要检查，跳过运行时检查与活体启动。输出目录与同名 ZIP 须未被占用。

| 交付项 | 用途 |
| --- | --- |
| 启动临场.cmd | 检查环境后启动本机服务。可用端口从 8000 开始查找。健康检查通过后打开默认浏览器。 |
| 环境自检.cmd | 核验依赖与模型，使用临时数据启动服务，完成后关闭并显示结果。 |
| app/ | 后端、Alembic 迁移、前端构建、模型及自检脚本。 |
| runtime/ | 便携 Python、FFmpeg 和 FFprobe。 |
| data/ | 初始仅有占位文件。首次启动后保存数据库、上传文件、导出和日志。 |
| manifest.json | 记录版本、构建时间、运行时状态和模型 SHA-256。 |

分发时发送完整 ZIP 和构建终端打印的 SHA-256。收件人把 ZIP 解压到可写目录，再双击「启动临场.cmd」。目标机无需预装 Python、Node.js 或 FFmpeg。关停时在启动窗口按 Ctrl+C，待服务退出后备份整个 `data/`。遇到启动问题可先运行「环境自检.cmd」，再检查 `data/logs/app.log`。

应用更新包用于复用同一运行时。

```powershell
$update = Join-Path $env:TEMP '临场 应用更新'
& 'backend\.venv\Scripts\python.exe' -B scripts/build_portable_windows.py --output-dir $update --app-only --zip
```

更新前关闭服务，备份原 `data/`、`app/`、启动脚本与清单。将更新 ZIP 解压到临时目录，用其中的 `app/` 整目录替换目标机旧 `app/`，并更新根目录两个启动脚本和 `manifest.json`。保留原 `runtime/` 和 `data/`，再运行「环境自检.cmd」。整目录替换可清除新版已移除的模块或模型。数据库可能在首次启动时迁移，回退时配套恢复升级前的应用与数据备份。若旧运行时缺少新版依赖，请使用新版完整包并迁入备份数据。
