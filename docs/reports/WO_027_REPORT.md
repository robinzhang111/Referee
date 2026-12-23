# WO-027 交付报告

## 变更文件

- backend/app/services/report_service.py 生成单场执裁复盘报告与跨场判例汇编，包含统计、裁判与标签、完整笔记和内嵌图像。复用现有复盘筛选和安全路径解析。
- backend/app/api/reports.py 实现两条 HTML 导出接口及 UTF-8 下载文件名。
- backend/app/api/router.py 挂载报告路由。
- tests/test_report_export_api.py 覆盖预览与下载、排序与统计、XSS 转义、关键帧表兼容和跨场组合筛选。
- docs/reports/WO_027_REPORT.md 记录交付和验证。

## 执行与结果

- Windows 项目 venv，CPython 3.14.3，pytest 9.2.0。在 backend 执行 .venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider ..\tests\test_report_export_api.py，4 项通过。
- 用 Headless Chromium 打开临时离线 HTML，确认内嵌 JPEG 可以解码、点击按钮调用一次 window.print()、打印模式隐藏操作栏、浏览器成功生成 PDF。验证后清理临时文件。
- 在 backend 执行全量 `.venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider`，509 项通过、1 项失败、零跳过，另有 167 个子测试通过和 1 条 Starlette 弃用警告。

## 契约与边界

- 预览与下载使用同一份自包含 HTML。PDF 由浏览器打印生成。报告样式、图片和打印操作均在文件内，运行时沿用项目已有的 FastAPI 和数据库访问层。
- 关键帧查询只读，兼容没有 clip_keyframes 表的数据库。缺失、越出文件存储根目录或图像类型不符的文件会跳过。用户文本按 HTML 内容转义，内容安全策略仅授权固定的打印事件处理器。
- 全量验收卡在 `tests/test_perf_and_stability.py::test_query_indexes_upgrade_and_downgrade`。该测试在 `upgrade head` 后要求版本为 `0003`，当前 `head` 是 `0004`。单独复跑重现失败。在临时库里把该测试的升级目标临时指定为 `0003` 后，原有索引、查询计划和降级断言全部通过。此验证仅在内存中替换测试目标，旧测试的持久修正待总控协调。
