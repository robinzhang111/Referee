# Referee Review V2

单进程 FastAPI + SQLAlchemy 2.x + Alembic + SQLite 后端。WO-001 提供统一核心数据库、比赛/裁判员/标签 API 和数据库备份恢复工具。

## 后端环境（PowerShell）

从项目根目录执行。必须使用 Python >= 3.11；不要使用 PATH 中的 `python`。

```powershell
& 'C:\Users\ruxua\AppData\Local\Programs\Python\Python314\python.exe' -m venv backend\.venv
Set-Location backend
& '.\.venv\Scripts\python.exe' -m pip install -e '.[dev]'
& '.\.venv\Scripts\python.exe' -m alembic upgrade head
& '.\.venv\Scripts\python.exe' -m uvicorn app.main:app --host 127.0.0.1 --port 8011
```

本机验证解释器为 Python 3.14.3。应用 lifespan 会运行 Alembic 升级并幂等初始化 29 个内置标签；导入 `app.main` 本身不会创建数据库。接口文档为 `http://127.0.0.1:8011/docs`，健康检查为 `/api/health`。

默认数据库为项目根目录的 `data/app.sqlite3`。配置支持环境变量 `DATA_DIR`、`DB_PATH`、`DEFAULT_PRE_ROLL_SEC`（默认 `12.0`）、`DEFAULT_POST_ROLL_SEC`（默认 `3.0`）。未指定 `DB_PATH` 时使用 `DATA_DIR/app.sqlite3`。显式相对路径相对于当前工作目录解析。

## 迁移与测试

在 `backend` 下执行全量测试，测试数据库和文件全部使用 pytest 临时目录：

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
& '.\.venv\Scripts\python.exe' -m pytest -v
& '.\.venv\Scripts\python.exe' -m pip check
```

`test_alembic_empty_database_upgrade` 会在全新 `tmp_path` 上实际调用 `python -m alembic upgrade head`，核对 11 张业务表、`alembic_version`、WAL、外键生效，以及迁移与 ORM 元数据一致。另有迁移降级/重建测试。

如需单独验证空库，从 `backend` 在独立 PowerShell 会话中执行：

```powershell
$taskCheckDir = Join-Path ([System.IO.Path]::GetTempPath()) ('referee-review-' + [guid]::NewGuid().ToString('N'))
$env:DATA_DIR = $taskCheckDir
$env:DB_PATH = Join-Path $taskCheckDir 'empty.sqlite3'
& '.\.venv\Scripts\python.exe' -m alembic upgrade head
& '.\.venv\Scripts\python.exe' -m alembic current
& '.\.venv\Scripts\python.exe' -m alembic check
```

## 本工单接口行为

接口字段以 `docs/API_CONTRACT.md` 第 1–4 节为准。比赛创建必须提供赛制、日期、主客队；裁判姓名会去除首尾空格后复用或创建。PATCH 的 `officials` 按岗位更新：未提供的岗位保留，空白姓名清除该岗位。将 `5v5` 改成 `3v3` 时，若已有 `U2`，必须同时传 `"officials": {"U2": ""}`，否则返回 `422`。PATCH 字段不能显式为 `null`。

`POST /api/system/backup` 接收 `{"target_dir":"D:/backups/new-directory"}`。目标必须不存在或为空目录；成功返回 `app.sqlite3` 路径、完整性/外键校验结果及文件 SHA-256。备份通过 SQLite Online Backup API 包含已提交的 WAL 数据。

恢复工具仅恢复数据库，调用示例：

```python
from app.db.backup import restore_database

restore_database("D:/backups/new-directory/app.sqlite3", "D:/restored/app.sqlite3")
```

恢复会先校验备份，拒绝覆盖已有目标数据库或其 WAL/SHM 文件。数据库备份不包含视频、音频或其他外部素材文件；切换恢复库前应先停止应用，再配置新的 `DB_PATH`。
