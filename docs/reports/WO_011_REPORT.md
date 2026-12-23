# WO-011 交付报告

## ① 改动与新增文件

- 后端配置：`backend/app/schemas/system.py`、`backend/app/services/pipeline_defaults_service.py`、`backend/app/api/system.py`。新增默认配置 GET/PUT、JSON 原子写入和注册表及权重探测。
- 后端流水线：`backend/app/schemas/media.py`、`backend/app/schemas/analysis.py`、`backend/app/api/media.py`、`backend/app/services/analysis_service.py`。上传可选自动分析，同一任务内逐条截片，通过现有 SSE 通道报告阶段和成功数。事件响应将已有的嵌套控球证据投影到 `evidence.team_timeline` 等字段。
- 前端：`frontend/src/pages/MatchDetailPage.tsx`、`frontend/src/pages/WorkbenchPage.tsx`、`frontend/src/components/AutoPipelineProgress.tsx`、`frontend/src/components/TeamTimeline.tsx`、`frontend/src/api/index.ts`、`frontend/src/api/mockData.ts`、`frontend/src/types/api.ts`，以及构建产物 `frontend/dist/`。
- 测试：`tests/test_auto_pipeline_api.py`、`frontend/src/__tests__/autoPipeline.test.tsx`。交付记录：本报告。

## ② 实际命令与结果

后端在 `backend` 使用项目独立环境 Python 3.14.3、pytest 9.2.0 和本机 FFmpeg。测试媒体、配置和数据库由各测试的临时目录隔离。沙箱重定向的长临时路径导致初次定向测试在素材写入阶段返回 500。经运行授权，在常规 Windows 临时目录完成全量验证。

```powershell
$tmp = Join-Path ([System.IO.Path]::GetTempPath()) ('rr11-' + [guid]::NewGuid().ToString('N').Substring(0,6))
.\.venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider --basetemp $tmp
```

- 全量 `416 passed, 1 warning, 167 subtests passed`，零失败、零跳过。警告来自现有 Starlette TestClient 的 httpx 弃用提示。
- 新增 API 测试覆盖权重选择顺序、无权重回退、保存与校验、默认上传兼容、重复上传去重和单条失败后继续出片。10 秒合成 MP4 自动生成两段 `ready` 片段，验证 JPEG 魔数及 MP4 Range 响应。恒定画面的起点结果标记为 `fallback`。

前端在 `frontend` 执行：

```powershell
npx tsc --noEmit
npm run test
npm run build
```

- TypeScript 零错误，Vitest 4 个文件共 37 项通过。新增测试覆盖默认上传开关、SSE 进度与片段列表刷新、工作台保存和自动截片表单，以及控球色带的显示与隐藏。
- Vite 完成生产构建并刷新 `frontend/dist/`。

## ③ 与工单的差异或已知边界

- `resolved` 返回实际注册表名称和三个候选模型的 `weights` 文件存在状态。模型文件是否可加载仍由实际推理验证。工单的权重分支使用临时占位文件测试，合成媒体闭环使用无权重时的默认检测器组合。
- 保持旧上传响应的键集合。只有触发后台任务时才返回 `auto_run_id`，其余情况按可选字段读取，默认值为 `None`。自动截片任务的 SSE 增加 `phase` 与 `clips_count`，原有事件计数含义保留。单片失败写日志，任务继续处理后续条目，界面显示未生成片段的事件数。
- 实赛长视频、生产权重推理和浏览器端播放由联调验收确认。本工单的验证证据来自真实 FFmpeg 合成媒体、HTTP 接口与 Vitest。

## ④ 遗留阻塞项

无。
