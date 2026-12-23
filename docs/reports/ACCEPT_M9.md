# M9 阶段整体验收报告（Windows 零依赖便携发行包与工作台重构）

- **验收日期**：2026-12-22
- **验收人**：Antigravity（总控 `00`）
- **涵盖工单**：
  - **WO-029**（Codex `08`）：Windows 零依赖便携绿色发行包构建器（含 `--app-only --zip` 增量更新模式）与一键离线自检体系（[WO_029_REPORT.md](WO_029_REPORT.md) · [PORTABLE_RELEASE.md](../PORTABLE_RELEASE.md)）
  - **WO-030**（Antigravity）：截片工作台裁判友好型 AI 优先重构
  - **WO-031**（Codex `06`）：真实 WCBA 录像哨声阈值校准 + `hybrid_whistle` 融合检测器（[WO_031_REPORT.md](WO_031_REPORT.md)）
  - **WO-032**（Codex `06`）：自动适配微调单分类 ONNX 模型 + 正式上线微调版 `frame_mn10`（[WO_032_REPORT.md](WO_032_REPORT.md)）

---

## 1. 验收结论

**准予通过（M9 全项 `✅ 已验收`，至此 M1–M10 全里程碑全部完成）。**

---

## 2. WO-029 专项核验结果

### 2.1 自动化回归
- `backend\.venv\Scripts\python.exe -m pip check`：`No broken requirements found.`
- `tests/test_portable_bundle.py`（`-c pyproject.toml`）：**5 passed, 0 failed**（0.86s），覆盖 `--dry-run`、增量包 `--app-only --zip`、隐私隔离（不含开发库/`.env`/`__pycache__`）、中文空格路径、健康包与损坏包诊断。
- 全量后端回归（Codex `08` 报告，无额外代码改动）：**546 passed, 167 subtests passed, 0 failed**。

### 2.2 实机真包构建与活体自检（临时目录，含中文与空格路径）
- **完整便携包**（`--output-dir "%TEMP%\...\临场 便携验收"`）：
  - 构建内建自检与独立调用包内 Python（`runtime\python\python.exe -I -B -X utf8 app\scripts\doctor_portable.py --bundle-root ... --smoke --json`）**双双通过**；
  - 包内 Python `3.14.3`、FFmpeg / FFprobe `9.0.2` 全部就绪；
  - 隔离临时 `DATA_DIR` 下 `uvicorn` 活体请求 `/api/health`、`/`、`/api/detectors` 均返回 **HTTP 200**，服务优雅退出。
- **轻量增量更新包**（`--app-only --zip`）：
  - 成功生成 `*-app-update.zip`（**32,008,353 字节**，约 30.5 MiB），跳过 `runtime/` 与 `data/`，包含最新 `app/`（含 Alembic `0006`、`frontend/dist/`、微调版 `frame_mn10`）、`manifest.json` 及根目录启动脚本，后续局部优化可直接覆盖目标机 `app/` 实现无损升级。
- 验证结束后临时目录已自动清理，仓库零残留。

---

## 3. 分发与人工复核提示

- 如需立即给其他裁判试用，执行以下命令即可直接生成完整 ZIP 发行包：
  ```powershell
  & 'backend\.venv\Scripts\python.exe' -B scripts/build_portable_windows.py --output-dir "$env:TEMP\临场-裁判复盘工作台V2" --zip
  ```
- 注：干净无环境 Windows 10/11 目标机上的双击打开浏览器体验，可由你在首次实机拷给同事时顺手确认。
