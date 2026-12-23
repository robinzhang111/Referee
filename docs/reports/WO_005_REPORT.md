# WO-005 交付报告

日期：2026-12-01。实施范围：React / Vite / TypeScript / Tailwind 前端工作台。

## ① 新增文件列表

所有项目写入均位于 `frontend/` 与本报告，未修改 `backend/`、`scripts/`、根目录 `tests/`、接口契约、路线图或两个旧目录。

- 工程：`frontend/package.json`、`package-lock.json`、`tsconfig.json`、`vite.config.ts`、`index.html`、`.gitignore`、`.env.mock`、`.env.example`、`README.md`。
- 应用入口与样式：`frontend/src/main.tsx`、`App.tsx`、`styles.css`。
- 契约与接口：`frontend/src/types/api.ts`、`src/api/client.ts`、`index.ts`、`mockData.ts`。
- 组件：`frontend/src/components/Layout.tsx`、`MatchFormModal.tsx`、`WaveformTimeline.tsx`、`TagPicker.tsx`、`ReviewDrawer.tsx`、`ui.tsx`。
- 页面：`frontend/src/pages/MatchesPage.tsx`、`MatchDetailPage.tsx`、`WorkbenchPage.tsx`、`ReviewLibraryPage.tsx`、`RefereesPage.tsx`。
- 测试：`frontend/src/__tests__/setup.ts`、`app.test.tsx`。
- 本地演示素材：`frontend/public/court.svg`、`mock-court.mp4`（180 秒合成画面和音频，762,027 bytes）。
- 构建产物：`frontend/dist/index.html`、`dist/assets/index-CfueGwaZ.css`、`dist/assets/index-Cm8m_DPa.js`、`dist/court.svg`、`dist/mock-court.mp4`。
- 本地验收截图：`frontend/qa/`，已加入忽略规则，不作为运行依赖；依赖与下载缓存也位于 `frontend/` 内。
- 本报告：`docs/reports/WO_005_REPORT.md`。

交付页面涵盖比赛与裁判 CRUD、记录表上传替换/预览、多素材上传进度/去重/信息编辑、本场片段与复盘、Canvas 波形及哨声候选/拖拽选区/数值微调、视频快捷键、检测器与参数/SSE 进度/批次保留、人工标哨、单条及批量截片、忽略误报、18 项犯规 + 11 项违例 + 自定义标签多选、跨场组合检索/分页、复盘修订历史与 JSON/CSV 导出。删除比赛、片段、素材、裁判均经过确认弹窗，默认聚焦取消。

## ② 实际执行命令与结果

执行目录：`D:\My_project\裁判员数据库\referee-review-v2\frontend`。

| 命令 | 实测结果 |
| --- | --- |
| `node --version` / `npm --version` | `v24.19.0` / `11.17.0` |
| `npm install --cache .npm-cache --fetch-retries=0` | 成功；新增 181 个包，审计 188 个包，0 漏洞。最初受限网络的安装尝试出现 EACCES，联网权限下重试成功。 |
| `npx tsc --noEmit` | 通过，零类型错误。 |
| `npm run test` | Vitest 4.1.12：1 个测试文件、14 个测试全部通过，0 失败、0 跳过、0 未处理异常。最终执行约 6.00 秒。 |
| `npm run build` | 通过；Vite 7.3.8，1606 个模块；最终构建约 2.98 秒。JS 342.29 kB（gzip 109.67 kB），CSS 26.77 kB（gzip 7.31 kB）。 |
| `npm ls --depth=0` | 依赖树完整；React / React DOM 19.3.1、TypeScript 5.9.3、Tailwind 4.3.5。具体版本锁定于 package-lock.json。 |
| `npm run dev:mock -- --port 5175 --strictPort` | 本地 Mock 服务启动成功，浏览器访问正常；验收结束停止临时服务。 |

自动化用例覆盖：3v3 隐藏且清空 U2、编辑请求不泄漏只读字段；删除默认取消焦点；波形选哨/点击定位/拖拽/键盘调整及边界裁剪；18+11 多选及自定义标签；跨场多条件筛选与重置；复盘保存和版本追加；StrictMode 媒体元数据回调与快捷键隔离；人工标哨/单条截片/删除；微调来源 manual、忽略、批量截片；模拟检测进度及批次隔离/订阅清理；真实 fetch 错误/204/断网/查询编码；模式切换；关联裁判/内置标签删除限制；CSV BOM 与筛选内容。

使用独立 `agent-browser` 会话完成实际浏览器验收：

- 视频 `duration=180`、`readyState=4`；候选预播、起点微调保存、检测进度完成并显示新批次；方向键从 30.0 移到 30.5 秒，`M` 人工标哨成功。
- 多媒体上传成功；相同文件再次上传提示 SHA-256 重复跳过；记录表图片上传成功。
- 3v3 切换后不存在 U2 输入；删除片段弹窗默认焦点为「取消」；已关联裁判删除失败信息在弹窗内可见。
- 复盘抽屉展示 29 个内置标签，保存摘要后显示已追加修订记录。
- 1440px 桌面与 390px 窄屏截图已查看；320px 下比赛列表、详情、截片台、复盘库、裁判页与比赛表单均无文档横向溢出。
- 浏览器初验发现媒体元数据事件被延迟状态更新读取后失效的问题，已修复并加入 StrictMode 回归用例；最终全新浏览器会话的工作台/复盘库错误列表均为空。

未运行 Python 或后端 pytest；本工单为纯前端，自动测试仅使用 jsdom 与独立内存 Mock，不访问项目 `data/`。

## ③ 与工单差异及已知边界

- 无新增 API 路径、参数或枚举；开发代理 `/api` 固定指向 `http://127.0.0.1:8000`，输出为 `frontend/dist`。
- Mock：`npm run dev:mock` 通过 `.env.mock` 设置 `VITE_MOCK_API=1`；也支持 `.env.local` 或顶栏开关。开关立即生效、重新挂载页面，其 `localStorage` 选择优先于环境变量。默认生产构建使用真实 API；可用 `npm run build -- --mode mock` 生成默认 Mock 的演示构建。
- Mock 数据仅在页面内存，刷新重置；合成视频、模拟波形、模拟检测均明确标注。Mock 截片是原素材区间播放，不生成 MP4；Mock 无数据库备份。真实失败不会自动回退 Mock。
- 内置标签名称与顺序取自 WO-001；当前模拟检测器只有窄带基线与 fallback_window，不将兜底结果标作 AI 起点。界面支持全部三种 start_source 的独立样式，人工微调保存遵守 PATCH 字段范围。
- `API_CONTRACT.md` 未展开 ClipOut / ClipWithReviewOut / ClipSearchItem 全部字段；前端采用契约描述及 WO-001 的必要字段，复盘详情从专用端点读取。后端合拢时需确认这些组合响应的层级与空值，尚不能声称真实后端零差异联调已完成。
- 导出端点只支持 match_id / tag_id / review_status；界面明确显示导出范围，不把其他检索参数传给导出接口。
- 批量截片仅按接口返回排队数量；未定义作业查询端点，界面提供刷新候选/片段查看结果。
- PDF 记录表使用浏览器预览；Excel 等格式提供原文件下载。真实后端/SSE/Range/FFmpeg 截片与同源静态托管留待后续合拢验收，未修改后端或启动脚本。

## ④ 遗留阻塞项

前端实现与本工单指定验证无阻塞。后续需由波次验收窗口汇总其他并行工单；待 WO-002B / WO-003B / WO-004 合拢后，在前后端联调窗口核验真实响应、上传、媒体流、SSE、截片及导出闭环。
