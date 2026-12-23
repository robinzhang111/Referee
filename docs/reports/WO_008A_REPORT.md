# WO-008A 交付报告

## 1. 新增文件

- `scripts/import_legacy_library.py`：仅依赖 Python 标准库的离线迁移 CLI；保留比赛/素材 ID，拆分裁判关联，校验源文件与复制结果，支持幂等重跑、预演和 JSON 报告。
- `tests/test_legacy_import.py`：标准库 unittest，兼容 pytest；每例使用 `TemporaryDirectory`，自建旧版 V3 数据库、11 表 V2 数据库与素材夹具。
- `docs/reports/WO_008A_REPORT.md`：本报告。本窗口未修改 backend、frontend、其他测试/脚本及旧目录；只读查阅了旧 `比赛资料库/library.py`。

## 2. 实际执行与结果

解释器：`D:\My_project\裁判员数据库\referee-review-v2\backend\.venv\Scripts\python.exe`，Python **3.14.3**；pytest **9.2.0**。未安装额外依赖。测试关闭字节码与 pytest 缓存写入。

在项目根目录执行：

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
& 'backend\.venv\Scripts\python.exe' -B -X utf8 -m unittest discover -s tests -p test_legacy_import.py -v
& 'backend\.venv\Scripts\python.exe' -B -X utf8 -m pytest -p no:cacheprovider --noconftest tests/test_legacy_import.py -q
```

- unittest：**18 项通过，0 失败、0 跳过**；pytest：**18 passed in 5.99s**。覆盖预演零写入、目标不存在时预演、字段/UTC 映射、3v3 忽略 U2、裁判复用、媒体类型与 SHA-256、重复 ID/同场摘要跳过、坏/缺文件、路径越界、同名冲突、复制失败回滚、复制结果损坏、数据库事务回滚、报告原子替换和 WAL 保护。
- 额外执行 `backend\.venv\Scripts\python.exe -B -X utf8 -`（标准输入验证程序）：在夹具临时目录中使用当前 WO-001 实际 Alembic 迁移建库，成功导入 **2 场比赛、3 名裁判、5 份素材**；SQLAlchemy ORM 可正确读取 UTC 时间；再次执行全部跳过。未修改后端源码或真实数据库。
- 额外在 `backend/` 执行 `.venv\Scripts\python.exe -B -X utf8 -m pytest -p no:cacheprovider ..\tests -v`：当时收集 70 项，运行停在 WO-001 的 `test_health_and_settings_environment`，已中断；**不能据此宣称整库测试通过**。
- 初次新增报告测试时，沙箱禁止创建临时硬链接（WinError 5）；已改为检查报告替换后的文件标识变化，无跳过项。最终专属 pytest 结果如上。

## 3. 契约差异与已知边界

- 表名、字段与 CLI 参数保持工单契约。按本工单授权直接使用 `sqlite3`，不依赖后端 ORM；正式导入要求目标库已由 WO-001 完成迁移，脚本不建表、不升级旧库。预演允许目标库/素材目录尚不存在。
- 来源验证 `application_id=0x4D4C4942`、`user_version=3`。采用 `mode=ro&immutable=1`，防止只读连接创建 WAL/SHM；发现源库或目标库非空 WAL/回滚日志即拒绝，需关闭对应程序并确认日志已正常清理。运行期间应保持两端数据库及素材静止。
- 兼容旧源码实际存在的 `record_sheet -> scoresheet`；`image` 仅在文件名/显示名/路径可识别为记录表时映射，否则明确失败跳过。`document -> doc`；不虚构媒体时长、音轨或 AI 数据。
- `venue`、`round_name`、自由文本 `officials` 及素材 `source` 在对应备注缺少其内容时追加保存；`camera/period` 映射至 `camera_label/period_label`。带时区时间统一 UTC；无时区旧时间按 UTC 解释。
- JSON 中 `matches/referees/media_files` 各含 `pending/imported/skipped/failed`；预演用 `pending`，正式导入用 `imported`；裁判按唯一姓名计数。另列 `warnings/errors`。退出码：0 无错误，1 存在逐条错误且其余继续，2 全局前置条件或报告输出等失败。
- 已存在比赛不覆盖字段或回填岗位；已有媒体 ID/同场 SHA-256 直接跳过。未建索引的同名同内容目标文件可复用，不同内容拒绝覆盖。普通复制/事务失败回滚索引并清理新文件；断电或强制终止后的部分文件需人工核对，脚本不会覆盖它们。
- JSON 报告不得落入旧目录、目标素材目录或覆盖目标数据库；预演仅在显式指定报告路径时写该报告。所有验收数据均为临时夹具，未对用户真实旧库执行迁移或预演。

## 4. 遗留阻塞项

- 本工单交付无阻塞；真实迁移由波次验收后安排。
- 整库全绿未确认：请 WO-001 所属窗口排查上述健康检查停滞，再由 Gemini 第 1 并行波次验收窗口统一核验。
