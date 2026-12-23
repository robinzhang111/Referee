# 多特性分支分级分治协作指南（v2.0+）

> 适用范围：`referee-review-v2` 仓库在 `v2.0.0` 成品基线之后的所有新功能扩展（如 RK3588 实时 IRS、起点时序模型、局域网共享模式等）。

---

## 1. 三级协作结构

```text
main 分支（稳定成品 / 随时可打绿色便携包）
  └─ [Gemini] MAIN-00 | 主线总控与发版（仅在合并特性、修复主线热 Bug、打 Release 时使用）
        │
        ├─ feat/rk3588-live-irs 分支（示例特性 A）
        │    ├─ [Gemini] IRS-00 | RK3588实时IRS总控（架构、拆单、前端、验收）
        │    ├─ [Codex]  IRS-01 | 实时音视频采集与环形缓存
        │    ├─ [Codex]  IRS-02 | 流式哨声检测与0.3s瞬切入库
        │    └─ [Codex]  IRS-03 | RK3588硬件编码适配与部署脚本
        │
        └─ feat/<下一个新功能> 分支（未来按同样模板无限扩展）
             ├─ [Gemini] <简称>-00 | <特性名>总控
             └─ [Codex]  <简称>-01 / 02 ... | 子模块实施窗口
```

### 核心原则
1. **分支级隔离**：本地同一时间专注推进一个特性分支；该特性下所有子窗口共享同一套 `backend/.venv` 与 `frontend/node_modules`，靠**独占文件目录边界**并行开发，零重复装环境。
2. **文档物理隔离防合并冲突**：每个特性只读写自己的 `docs/features/<feature-slug>/`，合并回 `main` 时零文档冲突：
   ```text
   docs/features/<feature-slug>/
   ├─ SPEC.md               # 本特性需求、架构、冻结接口契约与硬件/运行边界
   ├─ WINDOW_CHECKLIST.md   # 本特性专属窗口表、工单进度与独占目录边界
   ├─ work-orders/          # 本特性专属工单（如 IRS-WO-001.md）
   └─ reports/              # 交付报告与特性整体验收报告（如 ACCEPT_IRS.md）
   ```
3. **开发完即归档旧窗口**：特性分支验收通过并合并进 `main` 后，关闭或归档该特性的所有 `<简称>-00/01/02` 聊天窗口，侧边栏永远只保留当前正在做的少数窗口。

---

## 2. 窗口命名规范（一眼分清谁管哪条分支）

| 平台 | 窗口角色 | 命名格式 | 示例 |
|---|---|---|---|
| **Gemini** | 主线稳定版总控 | `MAIN-00 \| 主线总控与发版` | `MAIN-00 \| 主线总控与发版` |
| **Gemini** | 某特性分支总控（兼前端/验收） | `<前缀>-00 \| <特性名>总控` | `IRS-00 \| RK3588实时IRS总控` |
| **Codex** | 某特性下的后端/硬件子窗口 | `<前缀>-01 \| <子模块名>` | `IRS-01 \| 实时采集与环形缓存` |

---

## 3. 新开任意「特性总控窗口」的冷启动开场白模板

以后每开一个新大功能（先建好 `feat/<feature-slug>` 分支），新开一个 Gemini 窗口，把下面这段填好方括号内容直接发给它，5 秒钟即可接手全部上下文：

```text
你是本仓库新特性分支的【特性总控窗口：<前缀>-00 | <特性名>总控】。
- 仓库路径：D:\My_project\裁判员数据库\referee-review-v2
- 目标 Git 分支：feat/<feature-slug>（请先用 git branch --show-current 确认处于该分支，严禁直接提交到 main）
- 特性文档目录：docs/features/<feature-slug>/

请先阅读根目录 AGENTS.md、docs/FEATURE_BRANCH_GUIDE.md 以及 docs/features/<feature-slug>/SPEC.md 和 WINDOW_CHECKLIST.md。
你的职责是：
1. 维护本特性的 SPEC.md、WINDOW_CHECKLIST.md 与 work-orders/；
2. 负责本特性的架构拆单、前后端接口契约冻结、frontend/ 实现与最终全量验收；
3. 为我生成面向 Codex 子实施窗口（<前缀>-01 / 02 ...）的自包含提示词（严格划分独占写边界）。

确认完当前分支与文档状态后，请给出本特性的第 1 波次并行开发计划。
```

---

## 4. 特性合并回 `main` 的标准收尾命令

当某特性总控窗口完成最终验收（全量 `pytest` + 前端 `tsc`/`vitest`/`vite build` 全绿）后，切回 `MAIN-00` 或在终端执行：

```powershell
git checkout main
git merge --no-ff feat/<feature-slug> -m "feat: merge <feature-slug> into main"
git tag -a v2.x.0 -m "Release <特性名>"
git push origin main --tags
```
