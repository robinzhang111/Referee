# WO-001 轻量交付报告

## ① 新增/改动文件

- 根目录：`.gitignore`、`README.md`。
- 环境与迁移：`backend/pyproject.toml`、`backend/alembic.ini`、`backend/alembic/env.py`、`backend/alembic/versions/0001_initial_schema.py`；创建独立 `backend/.venv/`。
- 应用骨架：`backend/app/__init__.py`、`backend/app/config.py`、`backend/app/main.py`。
- 数据层：`backend/app/db/__init__.py`、`base.py`、`session.py`、`models.py`、`seed.py`、`backup.py`。
- 请求/响应模型：`backend/app/schemas/__init__.py`、`match.py`、`referee.py`、`tag.py`、`backup.py`。
- 业务层：`backend/app/services/__init__.py`、`match_service.py`、`referee_service.py`、`tag_service.py`。
- 基础路由：`backend/app/api/__init__.py`、`router.py`、`matches.py`、`referees.py`、`tags.py`、`system.py`。
- 自动化测试：`tests/conftest.py`、`tests/test_schema_and_seed.py`、`tests/test_matches_api.py`、`tests/test_referees_and_tags_api.py`、`tests/test_backup_restore.py`。
- 本报告：`docs/reports/WO_001_REPORT.md`。

## ② 实际 Python、命令与验证结果

- 日期：2026-12-01。
- venv 基解释器：`C:\Users\ruxua\AppData\Local\Programs\Python\Python314\python.exe`，**Python 3.14.3**。
- 实际测试解释器：`D:\My_project\裁判员数据库\referee-review-v2\backend\.venv\Scripts\python.exe`；`include-system-site-packages = false`。未使用 PATH 中 Python 3.8.15，未使用旧目录内的解释器。
- 创建环境：在项目根目录执行 `& 'C:\Users\ruxua\AppData\Local\Programs\Python\Python314\python.exe' -m venv backend\.venv`。
- 安装依赖：在 `backend` 执行 `& '.\.venv\Scripts\python.exe' -m pip install -e '.[dev]' --retries 1 --timeout 30`，成功。FastAPI 0.165.0、SQLAlchemy 2.1.9、Alembic 1.20.1、Pydantic 2.14.4、pytest 9.2.0、httpx 0.29.0。
- 空库迁移：在 `backend` 使用该 venv 的 Python，对 `TemporaryDirectory` 中不存在的数据库路径实际调用 `python -B -m alembic upgrade head`、`alembic current`、`alembic check`，退出码全部为 `0`。结果为 `0001 (head)`、**11 张业务表 + alembic_version**、`foreign_keys=1`、`journal_mode=wal`、`integrity_check=ok`、`foreign_key_check=[]`，且 `No new upgrade operations detected.`；临时目录已自动清理。
- 全量测试：在 `backend` 执行 **`& '.\.venv\Scripts\python.exe' -m pytest -v`**，结果 **128 passed、105 subtests passed、1 warning，耗时 22.07 秒；零失败、零跳过**。覆盖当前 `tests/` 全部测试，包含并行窗口交付的媒体、检测器和旧库导入工具测试；未修改这些测试或模块。
- 本工单覆盖：空库迁移/降级重建与 ORM 一致性；所有枚举 CHECK、联合唯一约束、外键 RESTRICT/CASCADE/SET NULL；精确 18+11 标签与重复 Seed；比赛和裁判 CRUD、岗位绑定、3v3/U2 拒绝与原子更新、筛选排序、基础统计；标签保护与自定义标签删除；在线备份包含 WAL 已提交数据、拒绝覆盖、SHA-256、无效备份拒绝、恢复后 11 表数据逐项一致。
- 依赖检查：`& '.\.venv\Scripts\python.exe' -m pip check` 返回 `No broken requirements found.`。
- 隔离与边界：测试使用临时目录，项目根 `data/` 未创建。本窗口未编辑 `backend/app/media/`、`backend/app/detectors/`、`frontend/`、`scripts/`，未访问或修改两个旧目录；未修改工单、接口契约、路线图。工作目录无 Git 仓库，未声称通过 Git diff 或全目录哈希证明其他窗口的零变更。

## ③ 与工单的差异或已知边界

- 表名、字段名、枚举及 API 路径未改名。应用启动通过 Alembic 升级后再幂等 Seed，不使用 `create_all` 替代迁移。
- `PATCH officials` 按岗位合并：省略岗位保留、空白姓名移除；5v5 改 3v3 若残留 U2 返回 `422`，可同次显式清空 U2。PATCH 显式 `null` 返回 `422`。
- 备份仅包含数据库，不包含外部素材；恢复函数拒绝覆盖已有数据库及 WAL/SHM 文件，不提供工单未约定的 HTTP 恢复路由。
- 为兼容并行测试的 `app.*` 与 `backend.app.*` 导入，pytest 配置同时加入 `backend` 和项目根路径。首次全量收集因此失败，修正配置后全量通过。
- 沙箱阻止联网安装及 Windows asyncio `socketpair` 初始化；依赖安装和最终全量测试在授权环境完成。测试隔离仍保持 `tmp_path`，未为此改动业务代码。
- 唯一警告来自 Starlette TestClient 对 httpx 的弃用提示；当前测试全部通过。保留工单要求的 httpx 依赖，未屏蔽警告或新增替代依赖。
- 未进行媒体上传/流、AI 检测路由、前端联调或真实旧库迁移，均属其他工单范围。

## ④ 遗留阻塞项

无。本工单已具备提交 Gemini 第 1 并行波次验收的条件；本报告不代替其他工单或 M1 整体验收。
