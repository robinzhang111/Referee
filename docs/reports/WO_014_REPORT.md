# WO-014 交付报告

## ① 改动与新增文件

- 重切接口与服务：`backend/app/schemas/clip.py`、`backend/app/api/clips.py`、`backend/app/services/clip_service.py`。重切更新原片段区间、可选标题、SHA-256 和媒体文件引用，并保留原片段 ID、复盘、标签和修订。
- 教学包接口与服务：`backend/app/api/reviews.py`、`backend/app/services/review_service.py`。复用复盘库的全部筛选条件，导出带 UTF-8 BOM 的 `reviews.csv`、`reviews.json`、`README.txt` 和可用的实际 MP4。
- 前端：`frontend/src/components/ReviewDrawer.tsx`、`frontend/src/pages/ReviewLibraryPage.tsx`、`frontend/src/types/api.ts`、`frontend/src/api/index.ts`、`frontend/src/api/mockData.ts`、`frontend/src/api/mockZip.ts`，并刷新 `frontend/dist/`。
- 验证与交付：`tests/test_recut_and_zip_export.py`、`frontend/src/__tests__/recutAndPackage.test.tsx`、本报告。

## ② 实际命令与结果

后端在 `backend` 使用项目独立环境的 Python 3.14.3、pytest 9.2.0 和本机 FFmpeg / FFprobe。数据库及媒体夹具位于常规 Windows 临时目录。最终全量验证使用本机回环。

```powershell
$testBase = Join-Path ([System.IO.Path]::GetTempPath()) ('rr14-' + [guid]::NewGuid().ToString('N').Substring(0,6))
.\.venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider --basetemp $testBase ..\tests\test_recut_and_zip_export.py
$testBase += '-all'
.\.venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider --basetemp $testBase
```

- 定向测试 3 项通过。最终全量 `435 passed, 1 warning, 167 subtests passed in 114.74s`，零失败、零跳过，包含真实 Uvicorn 冒烟测试。警告来自 Starlette TestClient 的 httpx 弃用提示。
- 真实 10 秒 MP4 从 `[2.0, 5.0]` 重切为 `[1.0, 6.0]`，FFprobe 检查产物约 5 秒，SHA-256 与新 MP4 字节一致。原始素材、已有复盘及两版修订保持原值。非法区间、缩略图编码失败和数据库提交失败均保留原文件及原记录。
- 教学包测试交叉核对检索结果、ZIP CRC、CSV BOM、JSON 元数据、过滤后的片段路径和实际 MP4 字节。缺失和未就绪片段保留元数据并列入 README。

前端在 `frontend` 运行：

```powershell
npx tsc --noEmit
npm run test
npm run build
```

- TypeScript 零错误，Vitest 5 个文件共 40 项通过。新增测试覆盖重切后播放器与缩略图刷新、未保存的复盘笔记保留、当前筛选的下载链接、Mock ZIP 结构与文件内容。
- Vite 构建成功，生成 `dist/assets/index-CB7YHKwW.js` 并刷新入口。

## ③ 与工单的差异或已知边界

- 重切采用版本文件。先生成新 MP4 与 JPEG，再由一次数据库提交同时切换两个引用，API 片段身份保持原值。普通失败会清理本次产物，成功提交后清理旧文件。进程异常终止或 Windows 文件仍被占用时，磁盘上可能残留未引用的版本文件。
- 教学包生成期间使用临时磁盘文件，完成后分块返回。元数据包含所有匹配项，`clip_filename` 空值表示该片段未打包。真实后端包含实际截取的 MP4，Mock 包使用合成演示视频字节并在 README 标明区间以清单为准。

## ④ 遗留阻塞项

无。
