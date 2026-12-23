# Referee Review V2 开发路线图与进度总表

> 维护者：Antigravity（每次验收后更新）
> 项目根目录：`D:\My_project\裁判员数据库\referee-review-v2`
> 配套文档：[MASTER_PLAN.md](MASTER_PLAN.md) · [API_CONTRACT.md](API_CONTRACT.md) · [WINDOW_CHECKLIST.md](WINDOW_CHECKLIST.md)

## M1 — 第 1 并行波次（5 个 Codex 窗口可同时开工，零文件冲突）

| 工单编号 | 目标 | 独占目录 | 状态 | 工单文档 | 交付报告 |
|---|---|---|---|---|---|
| **WO-001** | 项目骨架、统一 11 表 DB 与基础 API | `backend/app/db,alembic,api(基础)` | `✅ 已验收` | [WO-001.md](work-orders/WO-001.md) | [WO_001_REPORT.md](reports/WO_001_REPORT.md) |
| **WO-002A** | FFmpeg 媒体核心引擎与文件存储工具 | `backend/app/media/` | `✅ 已验收` | [WO-002A.md](work-orders/WO-002A.md) | [WO_002A_REPORT.md](reports/WO_002A_REPORT.md) |
| **WO-003A** | 可插拔检测器协议、窄带哨声基线与兜底窗口 | `backend/app/detectors/` | `✅ 已验收` | [WO-003A.md](work-orders/WO-003A.md) | [WO_003A_REPORT.md](reports/WO_003A_REPORT.md) |
| **WO-005** | React/Vite/TS 完整前端工作台（含 Mock 模式） | `frontend/` | `✅ 已验收` | [WO-005.md](work-orders/WO-005.md) | [WO_005_REPORT.md](reports/WO_005_REPORT.md) |
| **WO-008A** | 旧 `比赛资料库` 一次性只读迁移与校验脚本 | `scripts/` | `✅ 已验收` | [WO-008A.md](work-orders/WO-008A.md) | [WO_008A_REPORT.md](reports/WO_008A_REPORT.md) |

> 第 1 并行波次验收报告：[ACCEPT_WAVE1.md](reports/ACCEPT_WAVE1.md)（2026-12-01 全项通过，准予放行波次 2）

## M1 — 第 2 波次（波次 1 验收后后端快速合拢与联调）

| 工单编号 | 目标 | 依赖 | 状态 | 工单文档 | 交付报告 |
|---|---|---|---|---|---|
| **WO-002B** | 素材上传去重、波形与 HTTP Range 播放 API 合拢 | `WO-001` + `WO-002A` | `✅ 已验收` | [WO-002B.md](work-orders/WO-002B.md) | [WO_002B_REPORT.md](reports/WO_002B_REPORT.md) |
| **WO-003B** | 异步检测队列、SSE 进度与单条/批量截片 API 合拢 | `WO-001` + `WO-002A` + `WO-003A` + `WO-002B` | `✅ 已验收` | [WO-003B.md](work-orders/WO-003B.md) | [WO_003B_REPORT.md](reports/WO_003B_REPORT.md) |
| **WO-004** | 复盘留痕、跨场多维检索、导出 API + `start.cmd` 静态托管联调 | `WO-001` + `WO-003B` + `WO-005` | `✅ 已验收` | [WO-004.md](work-orders/WO-004.md) | [WO_004_REPORT.md](reports/WO_004_REPORT.md) |
| **WO-005B** | 前端高频复盘快捷键、批量过滤与波次 2 契约联调打磨（并行独占 `frontend/`） | `WO-005` | `✅ 已验收` | [WO-005B.md](work-orders/WO-005B.md) | [WO_005B_REPORT.md](reports/WO_005B_REPORT.md) |
| **WO-006A** | 哨声检测多模型横评基准 CLI 工具（并行独占 `scripts/benchmark_whistle.py`） | `WO-002A` + `WO-003A` | `✅ 已验收` | [WO-006A.md](work-orders/WO-006A.md) | [WO_006A_REPORT.md](reports/WO_006A_REPORT.md) |

> 第 2 波次验收报告：[ACCEPT_WAVE2.md](reports/ACCEPT_WAVE2.md)（2026-12-14 全项通过，准予进入 M1 真实联调与整体验收）

## M2 — 高性价比 AI 模型接入与深度数据（M1 验收后按需开启）

| 工单编号 | 目标 | 状态 | 备注 |
|---|---|---|---|
| **WO-006** | 高性价比双模型 ONNX 哨声插件（`frame_mn10` + `CED-Tiny`）与准备工具 | `✅ 代码已验收（待3090权重实测）` | [WO-006.md](work-orders/WO-006.md) · [WO_006_REPORT.md](reports/WO_006_REPORT.md) |
| **WO-007** | 进攻起点视频识别插件（轻量运动切分 + ONNX 控球链底座） | `✅ 代码已验收（待真实权重实测）` | [WO-007.md](work-orders/WO-007.md) · [WO_007_REPORT.md](reports/WO_007_REPORT.md) |
| **WO-008** | 裁判员执裁与判罚统计看板（后端统计 API + 前端可视化页面） | `✅ 代码已验收（待浏览器实操）` | [WO-008.md](work-orders/WO-008.md) · [WO_008_REPORT.md](reports/WO_008_REPORT.md) |
| **WO-009** | 实验室 RTX 3090 哨声模型导出与篮球域微调工具包 | `✅ 代码已验收（待3090运行）` | [WO-009.md](work-orders/WO-009.md) · [WO_009_REPORT.md](reports/WO_009_REPORT.md) |

> M2 阶段代码与离线回归验收报告：[ACCEPT_M2.md](reports/ACCEPT_M2.md)（2026-12-14 离线回归全项通过，待 3090 权重回传与真实录像横评后冻结 M2）

## M3 — 完整同队进攻自动截片升级（3 个 Codex 窗口零冲突并行）

| 工单编号 | 目标 | 独占目录 | 状态 | 工单文档 | 交付报告 |
|---|---|---|---|---|---|
| **WO-010** | 同队完整进攻起点视觉引擎（ByteTrack + 球衣分队去裁判 + 同队球权状态机 + WASB 双路） | `backend/app/detectors/*` | `✅ 已验收` | [WO-010.md](work-orders/WO-010.md) | [WO_010_REPORT.md](reports/WO_010_REPORT.md) |
| **WO-011** | 「上传即自动出片」全自动流水线、智能默认检测器配置与工作台控球证据色带 | `backend/app/{api,services,schemas}/*`, `frontend/*` | `✅ 已验收` | [WO-011.md](work-orders/WO-011.md) | [WO_011_REPORT.md](reports/WO_011_REPORT.md) |
| **WO-012** | 实验室 RTX 3090 篮球视觉导出/微调工具包与进攻起点横评基准 CLI | `training/possession_3090/*`, `scripts/benchmark_possession.py` | `✅ 已验收` | [WO-012.md](work-orders/WO-012.md) | [WO_012_REPORT.md](reports/WO_012_REPORT.md) |

> M3 阶段整体验收报告：[ACCEPT_M3.md](reports/ACCEPT_M3.md)（2026-12-14 全项通过：417 pytest + 37 Vitest + Vite build 全绿）

## M4 — 工程收口与裁判实战增强（3 个 Codex 窗口零冲突并行）

| 工单编号 | 目标 | 独占目录 | 状态 | 工单文档 | 交付报告 |
|---|---|---|---|---|---|
| **WO-013** | 模型 Sidecar 契约统一（`sha256` / AudioSet 索引保护）与视觉控球调试叠画工具 | `backend/app/detectors/*`, `scripts/preview_possession_overlay.py` | `✅ 已验收` | [WO-013.md](work-orders/WO-013.md) | [WO_013_REPORT.md](reports/WO_013_REPORT.md) |
| **WO-014** | 片段原地微调重切（保留复盘与标签）+ 筛选片段/表格 ZIP 教学包一键导出（前后端） | `backend/app/{api,services,schemas}/{clip*,review*}.py`, `frontend/*` | `✅ 已验收` | [WO-014.md](work-orders/WO-014.md) | [WO_014_REPORT.md](reports/WO_014_REPORT.md) |
| **WO-015** | 3090 训练包打包/回传模型校验安装 CLI + 真实 `uvicorn` 全链路 E2E 冒烟脚本 | `scripts/sync_3090_bundle.py`, `scripts/e2e_smoke.py` | `✅ 已验收` | [WO-015.md](work-orders/WO-015.md) | [WO_015_REPORT.md](reports/WO_015_REPORT.md) |

> M4 阶段终验报告：[ACCEPT_M4.md](reports/ACCEPT_M4.md)（2026-12-14 全项通过：435 pytest + 40 Vitest + 真实独立 `uvicorn` E2E 冒烟 8/8 全绿；V2 全部工程开发圆满收官）

## M5 — 本机无 GPU 深度优化与裁判体验升级（3 个 Codex 窗口零冲突并行）

| 工单编号 | 目标 | 独占目录 | 状态 | 工单文档 | 交付报告 |
|---|---|---|---|---|---|
| **WO-016** | 无 GPU 本机算法原地兼容升级（哨声纯音度/自适应噪底 + 视频半场重心转移/淡入淡出） | `backend/app/detectors/{whistle_baseline,possession_video}.py` | `✅ 已验收` | [WO-016.md](work-orders/WO-016.md) | [WO_016_REPORT.md](reports/WO_016_REPORT.md) |
| **WO-017** | Windows NumPy 预热加固 + 批量复盘/删除 API + 系统维护中心后端（完整备份/孤儿体检/模型上传/旧库导入） | `backend/app/{main,db/backup,schemas,services,api}/*` | `✅ 已验收` | [WO-017.md](work-orders/WO-017.md) | [WO_017_REPORT.md](reports/WO_017_REPORT.md) |
| **WO-018** | 裁判专业播放器（慢放/逐帧/循环）+ 记录表灯箱缩放 + 批量复盘工具栏 + 系统维护页（前端） | `frontend/*` | `✅ 已验收` | [WO-018.md](work-orders/WO-018.md) | [WO_018_REPORT.md](reports/WO_018_REPORT.md) |

> M5 阶段整体验收报告：[ACCEPT_M5.md](reports/ACCEPT_M5.md)（2026-12-14 全项通过：451 pytest + 45 Vitest + 真实独立 `uvicorn` E2E 冒烟 8/8 全绿）

## M6 — 按需定向找片与双向语义定界（3 个 Codex 窗口零冲突并行）

| 工单编号 | 目标 | 独占目录 | 状态 | 工单文档 | 交付报告 |
|---|---|---|---|---|---|
| **WO-019** | 终点识别协议 `ReportingEndDetector`（离线/Pose）+ 按需 VLM 双向语义插件 + 局部时间窗秒级搜哨 | `backend/app/detectors/*` | `✅ 已验收` | [WO-019.md](work-orders/WO-019.md) | [WO_019_REPORT.md](reports/WO_019_REPORT.md) |
| **WO-020** | Alembic 0002 `end_source` 迁移 + 默认切按需模式 + `targeted-whistle-search` / `refine-boundaries` API | `backend/alembic/*`, `backend/app/{db,schemas,services,api}/*` | `✅ 已验收` | [WO-020.md](work-orders/WO-020.md) | [WO_020_REPORT.md](reports/WO_020_REPORT.md) |
| **WO-021** | 「按记忆时间定向找片」批量时间输入面板 + 记录台框选 + 双向起止来源徽章与判定理由 + VLM 状态设置（前端） | `frontend/*` | `✅ 已验收` | [WO-021.md](work-orders/WO-021.md) | [WO_021_REPORT.md](reports/WO_021_REPORT.md) |

> M6 阶段整体验收报告：[ACCEPT_M6.md](reports/ACCEPT_M6.md)（2026-12-14 全项通过：468 pytest + 51 Vitest + 真实独立 `uvicorn` E2E 冒烟 8/8 全绿）

## M7 — 体育复盘工作室前端重构 + 后端性能/稳健性/调优升级（Antigravity 前端 + 3 Codex 后端四线并行）

| 工单编号 | 负责方 | 目标 | 独占目录 | 状态 | 交付报告 / 产物 |
|---|---|---|---|---|---|
| **WO-022** | Codex `02` | Alembic 0003 联合索引 + FFmpeg 快定位与并发批量截片 + Windows 单实例锁 + 轮转日志 API | `backend/alembic/*`, `backend/app/{main,config,media,services,api,db/instance_lock}*`, `start.cmd` | `✅ 已验收` | [WO_022_REPORT.md](reports/WO_022_REPORT.md) |
| **WO-023** | Codex `07` | VLM 双向语义定界「两阶段粗到细精定位（1fps → 3fps 窄窗）」 | `backend/app/detectors/vlm_boundary.py` | `✅ 已验收` | [WO_023_REPORT.md](reports/WO_023_REPORT.md) |
| **WO-024** | Codex `06` | 哨声阈值自动网格调优 CLI（单次推理秒扫最优 F1）+ 升级 `e2e_smoke.py` 覆盖 M5/M6 | `scripts/tune_whistle_threshold.py`, `scripts/e2e_smoke.py` | `✅ 已验收` | [WO_024_REPORT.md](reports/WO_024_REPORT.md) |
| **WO-025** | Antigravity | Hudl / Synergy 体育复盘工作室前端重构（深色暗夜影院 + 一键切浅色 + 工作台大视野双栏重排） | `frontend/*` | `✅ 已验收` | `frontend/dist/` + `studioTheme.test.tsx` |

> M7 阶段整体验收报告：[ACCEPT_M7.md](reports/ACCEPT_M7.md)（2026-12-14 全项通过：491 pytest + 52 Vitest + 真实独立 `uvicorn` E2E 冒烟 13/13 全绿）

## M8 — 裁判真实使用体验抛光、画面定格标注与复盘报告（Antigravity 前端 + 2 Codex 后端三线并行）

| 工单编号 | 负责方 | 目标 | 独占目录 | 状态 | 工单文档 / 交付 |
|---|---|---|---|---|---|
| **WO-026** | Codex `02` | Alembic 0004 `clip_keyframes` 表 + 关键帧标注 API + ZIP 纳入标注图 + 3 档哨声灵敏度预设后端 | `backend/alembic/0004`, `models.py`, `clips/analysis/review/maintenance` | `✅ 已验收` | [WO-026.md](work-orders/WO-026.md) · [WO_026_REPORT.md](reports/WO_026_REPORT.md) |
| **WO-027** | Codex `06` | 离线自包含可打印「赛后执裁复盘简报（HTML/PDF）」生成引擎（单场 + 跨场，内嵌 Base64 缩略图与标注图） | `backend/app/services/report_service.py`, `api/reports.py`, `router.py` | `✅ 已验收` | [WO-027.md](work-orders/WO-027.md) · [WO_027_REPORT.md](reports/WO_027_REPORT.md) |
| **WO-028** | Antigravity | 搜索框修复、比赛卡片直达按钮、新手引导、顶栏移出 Mock、3 档灵敏度、`I/O` 快捷键、保存并下一条、Canvas 画圈/箭头标注器与报告导出 | `frontend/*` | `✅ 已验收` | `frontend/dist/` + `uxPolishAndAnnotator.test.tsx` |

> M8 阶段整体验收报告：[ACCEPT_M8.md](reports/ACCEPT_M8.md)（2026-12-16 全项通过：510 pytest + 56 Vitest + 真实独立 `uvicorn` E2E 冒烟 13/13 全绿）

## M9 — Windows 零依赖便携发行包与工作台裁判体验重构（Codex `08` + Antigravity 双线并行）

| 工单编号 | 负责方 | 目标 | 独占目录 | 状态 | 工单文档 |
|---|---|---|---|---|---|
| **WO-029** | Codex `08` | Windows 零依赖便携绿色包构建器（嵌入 Python + FFmpeg + `frontend/dist` + ONNX 权重 + 中文双击启动 + `--app-only` 增量更新）+ 一键离线自检与活体冒烟 | `scripts/build_portable_windows.py`, `scripts/doctor_portable.py`, `tests/test_portable_bundle.py`, `docs/PORTABLE_RELEASE.md` | `✅ 已验收` | [WO-029.md](work-orders/WO-029.md) · [WO_029_REPORT.md](reports/WO_029_REPORT.md) |
| **WO-030** | Antigravity | 截片工作台裁判友好型 AI 优先重构（首屏视频 + 一键 AI 自动截片控制条 + 右侧双页签默认「已生成片段」+ 术语去技术化 + 按需展开定向找片与高级设置） | `frontend/src/pages/WorkbenchPage.tsx`, `frontend/src/styles.css`, `frontend/src/__tests__/*` | `✅ 已验收` | [WO-030.md](work-orders/WO-030.md) |
| **WO-031** | Codex `06` | 真实 WCBA 录像哨声阈值校准（0.45 → 0.20）+ `hybrid_whistle` 物理窄带与 ONNX AI 融合检测器 | `backend/app/detectors/{whistle_hybrid,whistle_onnx,onnx_audio,registry}.py`, `services/{analysis,pipeline_defaults}_service.py` | `✅ 已验收` | [WO-031.md](work-orders/WO-031.md) · [WO_031_REPORT.md](reports/WO_031_REPORT.md) |
| **WO-032** | Codex `06` | 自动适配微调单分类 ONNX 模型（sidecar `[0]` 与阈值自动分流）+ 备份旧版并正式上线微调版 `frame_mn10` | `backend/app/detectors/{whistle_hybrid,whistle_onnx}.py`, `services/analysis_service.py`, `models/` | `✅ 已验收` | [WO-032.md](work-orders/WO-032.md) · [WO_032_REPORT.md](reports/WO_032_REPORT.md) |

> M9 阶段整体验收报告：[ACCEPT_M9.md](reports/ACCEPT_M9.md)（2026-12-22 全项通过：完整绿色包实机中文空格路径构建 + 独立 `doctor_portable --smoke` 全 200 + `--app-only --zip` 32 MB 增量包生成）

## M10 — 性能提速、大视频直连与快捷重切（Codex `06` + Codex `02` + Antigravity 三线并行）

| 工单编号 | 负责方 | 目标 | 独占目录 | 状态 | 工单文档 |
|---|---|---|---|---|---|
| **WO-033** | Codex `06` | 哨声推理帧级打分曲线缓存 + 灵敏度 0.1s 瞬切 + CPU 核数自适应线程提速 | `backend/app/detectors/{whistle_cache,whistle_onnx,whistle_hybrid,onnx_audio}.py`, `backend/tests/test_whistle_cache.py` | `✅ 已验收` | [WO-033.md](work-orders/WO-033.md) · [WO_033_REPORT.md](reports/WO_033_REPORT.md) |
| **WO-034** | Codex `02` | Alembic 0006 本机大视频「免复制直连入库」API（`/media/link`）+ 外部原片零误删保护 | `backend/alembic/0005`, `models.py`, `schemas/media.py`, `services/{media,analysis,clip,maintenance}_service.py`, `api/media.py` | `✅ 已验收` | [WO-034.md](work-orders/WO-034.md) · [WO_034_REPORT.md](reports/WO_034_REPORT.md) |
| **WO-035** | Antigravity | 复盘抽屉快捷 `-2s / +2s` & 当前点设起止一键重切 + 比赛详情页「关联本机大视频（免复制）」入口与 4 项体验升级 | `frontend/*` | `✅ 已验收` | `frontend/dist/` + `uxPolishAndAnnotator.test.tsx` |

> M10 阶段整体验收报告：[ACCEPT_M10.md](reports/ACCEPT_M10.md)（2026-12-20 全项通过：538 pytest + 58 Vitest + 真实独立 `uvicorn` E2E 冒烟 13/13 全绿 + 本机库升级至 `0006 (head)`）

## M11 — 真实录像实测反馈闭环修复（Codex `02` + Antigravity 双线并行）

| 工单编号 | 负责方 | 目标 | 独占目录 | 状态 | 工单文档 / 交付 |
|---|---|---|---|---|---|
| **WO-036** | Codex `02` | Windows 重切版本化防文件锁 + 连续补哨自动合并（`3.5s`）+ 单条/批量标记误报连带删片 + 手动勾选多哨合并截片（`POST /api/clips/merge`） | `backend/app/{api,schemas,services}/{clip*,analysis*}.py`, `tests/test_recut_and_whistle_workflow.py` | `✅ 已验收` | [WO-036.md](work-orders/WO-036.md) · [WO_036_REPORT.md](reports/WO_036_REPORT.md) |
| **M11-FE** | Antigravity | 整卡可点高亮、放开已截片复选框、一键「定位哨声」、批量「合并为 1 片 / 标误报并删片」、起止来源白话化、固定内置吹哨裁判站位（前导/追踪/中央） | `frontend/*` | `✅ 已验收` | `frontend/dist/` + `uxPolishAndAnnotator.test.tsx` |

> M11 阶段整体验收报告：[ACCEPT_M11.md](reports/ACCEPT_M11.md)（2026-12-22 全项通过：551 pytest + 60 Vitest + 真实独立 `uvicorn` E2E 冒烟 13/13 全绿）
