# WO-017 交付报告

## ① 改动与新增文件

- `backend/app/main.py` 在应用启动时预热 NumPy，在素材上传与孤儿清理之间设置互斥。
- `backend/app/schemas/review.py`、`backend/app/schemas/clip.py`、`backend/app/services/review_service.py`、`backend/app/services/clip_service.py`、`backend/app/api/reviews.py`、`backend/app/api/clips.py` 提供批量复盘和批量删除接口。批量复盘保留未指定字段，为每条片段追加修订。批量删除复用单片删除并列出缺失 ID。
- `backend/app/schemas/system.py`、`backend/app/api/system.py`、`backend/app/services/maintenance_service.py` 提供存储统计、孤儿预览及确认清理、模型状态及校验安装、旧库预演及导入。
- `backend/app/db/backup.py` 使用 SQLite Online Backup API 生成数据库快照，校验完整性、外键和快照中的文件引用，发布完整备份与清单。
- 新增 `tests/test_maintenance_and_batch_api.py` 和本报告。

## ② 实际命令与结果

在 `backend` 下使用项目独立环境的 Python 3.14.3、pytest 9.2.0、本机 FFmpeg 与 ONNX Runtime。测试数据使用独立临时目录。全量测试在允许本机回环的环境中执行。

```powershell
.\.venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider ..\tests\test_maintenance_and_batch_api.py
$testBase = Join-Path ([System.IO.Path]::GetTempPath()) ('rr17-final-' + [guid]::NewGuid().ToString('N').Substring(0,6))
.\.venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider --basetemp $testBase
```

- 专项测试 7 项通过，覆盖批量操作、批量复盘回滚、磁盘统计、孤儿重新引用保护、完整备份、真实 ONNX 加载、旧库 SHA-256 拒收与重复导入。
- 最终全量 `451 passed, 1 warning, 167 subtests passed in 110.93s`，零失败、零跳过，包含真实 Uvicorn 冒烟测试。警告来自现有 Starlette TestClient 的 httpx 弃用提示。

## ③ 与工单的差异或已知边界

- 同一批量复盘请求同时追加和移除某个标签时，以移除为准。重复片段 ID 按首次出现顺序合并。
- 完整备份的 `total_bytes` 包含数据库快照和复制文件。复制或校验失败时保留原目标状态。孤儿清理在删除前重新查询数据库引用，并与当前进程的上传、截片、重切互斥。
- 模型状态的 `installed` 表示槽位存在非空文件，上传接口另行验证 ONNX Runtime 可加载性。通过校验后以同目录原子替换发布每个文件，安装失败时恢复上一版。成功上传且无新 sidecar 时移除此前配套文件，避免旧元数据关联新模型。
- 旧库支持 V3，使用 `mode=ro&immutable=1`，存在未检查点日志时拒绝读取。验证采用合成旧库夹具，导入保留比赛、裁判分工、素材索引和原文件，不自动生成波形或发起检测。

## ④ 遗留阻塞项

无。
