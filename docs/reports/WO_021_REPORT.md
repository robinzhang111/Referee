# WO-021 交付报告

## ① 改动与新增文件

- `frontend/src/pages/MatchDetailPage.tsx` 默认按需归档录像，上传后提供指向对应素材的定向找片入口。保留整场自动扫描及截片开关。
- `frontend/src/pages/WorkbenchPage.tsx` 与新增 `frontend/src/components/TargetedSearch.tsx` 支持批量记忆时间和备注、搜索半径、局部搜哨与试听。只提交所选候选进行双向定界和自动截片，SSE 完成后刷新候选、来源、时间和可播片段。整场扫描收进次级折叠区。
- 新增 `frontend/src/components/TableZonePicker.tsx`、`BoundaryEvidence.tsx`，更新 `ProVideoPlayer.tsx` 和 `frontend/src/styles.css`。播放器支持按实际视频内容区框选和清除记录台，候选及事件详情显示双向来源与判定依据。
- `frontend/src/pages/MaintenancePage.tsx` 新增 VLM 端点和模型设置，显示后端提供的综合就绪状态。
- `frontend/src/types/api.ts`、`frontend/src/api/index.ts` 和 `mockData.ts` 支持 WO-020 新字段、两条定向接口与模拟任务。
- 新增 `frontend/src/__tests__/targetedAndBidirectional.test.tsx`，同步适配 `app.test.tsx`、`autoPipeline.test.tsx`。刷新 `frontend/dist/`，新增本报告。所有项目写入位于 WO-021 允许的范围。

## ② 实际执行命令与结果

在 `frontend/` 执行：

| 命令 | 最终结果 |
| --- | --- |
| `npx tsc --noEmit` | 通过，零类型错误 |
| `npm run test` | 7 个测试文件，51 项全部通过，其中原有 45 项、新增 6 项 |
| `npm run build` | 通过，Vite 7.3.8 转换 1619 个模块，刷新 `dist/` |

新增测试覆盖三种记忆时间格式与无效输入、局部搜索和哨声试听、按视频内容区计算记录台坐标、只对勾选候选定界和截片、双向徽章及理由刷新、默认上传与手动开启、VLM 配置就绪指示、真实模式的冻结请求路径和请求体、Mock VLM 终点与手工终点编辑。未执行 Python 或后端测试。

## ③ 与工单差异或已知边界

- 搜哨、定界、任务 SSE 和流水线配置沿用 WO-020 路径及字段。未框选时省略可选 `table_zone`。框选绑定当前素材，在页面内生效。
- WO-020 的 `resolved.vlm_configured` 代表 Key、端点、模型是否共同就绪。界面无法从这一字段单独判断 Key 是否存在，故显示综合状态，仅读写端点 URL 和模型名。
- Mock 将端点和模型均已填写视为模拟就绪，使用预置哨声和合成定界证据。真实检测速度、媒体画面上的框选效果、VLM 调用和 FFmpeg 片段生成尚未做实窗及真实后端联调。

## ④ 遗留阻塞项

前端实现、类型检查、Vitest 和构建无阻塞。等 WO-019 与 WO-020 合拢后，使用隔离录像验证真实定向窗口、归一化记录台区域、逐条 SSE、双向来源及片段播放闭环。
