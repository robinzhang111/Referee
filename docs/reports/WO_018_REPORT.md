# WO-018 交付报告

## ① 改动与新增文件

- 新增 `frontend/src/components/ProVideoPlayer.tsx`，在 `ReviewDrawer.tsx` 和 `WorkbenchPage.tsx` 复用。支持六档倍速、按素材 FPS 步进、区间循环与输入焦点隔离，保留原有截片选择和重切行为。
- 新增 `frontend/src/components/ScoresheetLightbox.tsx`，由 `frontend/src/pages/MatchDetailPage.tsx` 的记录表图片缩略图打开。支持滚轮与按钮缩放、拖动平移、复位及 Esc 关闭。
- 新增 `frontend/src/components/ReviewBatchToolbar.tsx`，接入 `frontend/src/pages/ReviewLibraryPage.tsx`。支持当页多选、状态修改、追加标签、删除确认与结果刷新。
- 新增 `frontend/src/pages/MaintenancePage.tsx`，由 `frontend/src/App.tsx` 和 `frontend/src/components/Layout.tsx` 注册导航。实现存储排行、完整备份、孤儿体检清理、模型槽位与上传、旧库预演与确认导入。
- 更新 `frontend/src/api/index.ts`、`frontend/src/api/mockData.ts`、`frontend/src/types/api.ts` 与 `frontend/src/styles.css`，补充冻结契约的客户端接口、内存 Mock 和样式。
- 新增 `frontend/src/__tests__/maintenanceAndBatch.test.tsx`，刷新 `frontend/dist/`，输出本报告。项目写入限定在工单允许的两个范围内。

## ② 实际执行命令与测试结果

在 `frontend/` 下执行：

| 命令 | 结果 |
| --- | --- |
| `npx tsc --noEmit` | 通过，零类型错误 |
| `npm run test` | 6 个测试文件、45 个用例全部通过。原有 40 个用例及新增 5 个用例均通过 |
| `npm run build` | 通过，Vite 7.3.8 刷新 `dist/`，转换 1616 个模块 |

新增用例覆盖播放器倍速、逐帧、循环、输入隔离，灯箱缩放与取消事件，批量状态、追加标签、修订与删除确认，维护页的存储、备份、孤儿预览及清理、模型槽位、旧库预演与确认导入，以及真实客户端请求的 WO-017 路径、JSON 字段和 multipart 字段。初次回归发现 Mock 重切地址丢失区间片段，已恢复并通过原重切用例。未执行 Python、后端 pytest 或真实维护操作。

## ③ 与工单的差异或已知边界

- 批量与维护请求沿用 WO-017 的路径与字段名，模型上传 `slot` 使用约定的 ONNX 文件名。WO-017 未展开模型查询响应 JSON，前端与 Mock 采用 `items[]` 包装和 `slot`、`installed`、`size_bytes`、`has_meta`、`sha256` 字段。旧库响应按服务端返回的汇总键和列表渲染，无需预设固定的计数键。
- 帧步进使用浏览器视频时间定位，未知 FPS 回退 30。可变帧率素材仍依赖浏览器解码与时间定位精度，本次没有用真实录像逐帧比对。PNG、JPEG、WebP 记录表使用图片灯箱，PDF 保留原预览。
- Mock 完整备份、孤儿清理、模型安装和旧库导入只更新内存。模型上传 Mock 检查文件及可选元数据、计算 SHA-256，ONNXRuntime 加载校验由真实后端执行。Mock 可用 `npm run dev:mock` 或顶栏开关启用。

## ④ 遗留阻塞项

前端交付和自动化验收无阻塞。WO-017 合入后需核对模型槽位响应结构，并验证真实上传、备份、孤儿清理及旧库迁移。实际录像逐帧精度与灯箱拖拽尚未做实窗验证。
