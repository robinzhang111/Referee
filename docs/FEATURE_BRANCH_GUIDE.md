# 多特性分支与精简常驻角色协作指南（v2.3+）

> 适用范围：`referee-review-v2` 仓库的所有后续新功能开发与迭代。

---

## 1. 精简常驻角色结构

不再为每个串行特性反复新建一次性 `<PREFIX>-00` / `<PREFIX>-01` 窗口，改为**常驻角色复用 + Git 特性分支隔离**：

```text
main 分支（稳定成品 / 随时可发版与打包）
  └─ [Gemini] MAIN-00 | 主线总控与发版（常驻：合入特性、主线热修复、打标发版）
        │
        └─ feat/<feature-slug> 分支（每个大功能独立一条特性分支）
             ├─ [Gemini] FEAT-00 | 特性开发与验收（常驻：架构、契约、拆单、前端、验收；做完 /compact 复用）
             ├─ [Codex]  CODEX-01 | 后端/端侧主力实施（常驻：顺序执行工单，清空/压缩上下文复用）
             └─ [Codex]  CODEX-02 | 临时并行实施（仅在存在互斥写边界的并行工单时启用，封顶 2 窗）
```

> 仅当**两个特性分支真的需要在同一时间并行开发**时，才临时加开第 2 个 Gemini 特性窗；日常串行推进始终保持 **Gemini 2 窗 + Codex 1~2 窗** 的极简布局。

### 核心原则（保持不变）
1. **分支级隔离**：`main` 永远保持稳定可发布；每个新大功能独立切出 `feat/<feature-slug>` 分支，共享同一套本地 `backend/.venv` 与 `frontend/node_modules`，严禁在 `main` 直接开发半成品。
2. **文档物理隔离防合并冲突**：每个特性只读写自己的 `docs/features/<feature-slug>/`，合并回 `main` 时零文档冲突：
   ```text
   docs/features/<feature-slug>/
   ├─ SPEC.md               # 本特性需求、架构、冻结接口契约与边界
   ├─ WINDOW_CHECKLIST.md   # 本特性工单进度、承接角色与互斥写边界
   ├─ work-orders/          # 本特性专属工单（如 <PREFIX>-WO-001.md）
   └─ reports/              # 交付报告与特性整体验收报告（如 ACCEPT_<PREFIX>.md）
   ```
3. **互斥写边界**：启用 `CODEX-02` 并行时，必须与 `CODEX-01` 和 `FEAT-00` 划定完全互不重叠的独占写文件清单，防止文件踩踏。

---

## 2. 窗口命名与复用规则

| 平台 | 窗口名称 | 常驻 / 临时 | 职责与复用方式 |
|---|---|---|---|
| **Gemini** | `MAIN-00 \| 主线总控与发版` | **常驻** | 守护 `main`、切出新分支、合入特性、打 Release 标签与主线热修复 |
| **Gemini** | `FEAT-00 \| 特性开发与验收` | **常驻** | 负责当前 `feat/<slug>` 的架构、契约、拆单、前端实现与验收；合入 `main` 后原地执行 `/compact` 切入下一特性 |
| **Codex** | `CODEX-01` | **常驻** | 顺序执行特性工单，交付报告并清空/压缩上下文复用 |
| **Codex** | `CODEX-02` | **按需临时（封顶 2 窗）** | 仅当存在与 `CODEX-01` 文件边界完全互斥的并行工单时启用，做完即关 |

---

## 3. 在常驻 `FEAT-00` 切换新特性的冷启动指令模板

每个新特性合入 `main` 后，先在 `FEAT-00` 执行 `/compact`，再把下面这段填好方括号发给它即可直接切入下一个特性：

```text
请切换进入新的特性任务（复用当前常驻窗口 FEAT-00 | 特性开发与验收）：
- 仓库路径：D:\My_project\裁判员数据库\referee-review-v2
- 目标 Git 分支：feat/<feature-slug>（请先用 git branch --show-current 确认处于该分支，严禁直接提交到 main）
- 特性文档目录：docs/features/<feature-slug>/

请先阅读根目录 AGENTS.md、docs/FEATURE_BRANCH_GUIDE.md 以及 docs/features/<feature-slug>/SPEC.md 和 WINDOW_CHECKLIST.md。
你的职责是：
1. 维护本特性的 SPEC.md、WINDOW_CHECKLIST.md 与 work-orders/；
2. 负责架构拆单、前后端接口契约冻结、frontend/ 实现（如有前端）与最终全量验收；
3. 按「常驻 CODEX-01 顺序执行，仅在写边界完全互斥时临时启用 CODEX-02（封顶 2 窗）」原则签发自包含 Codex 提示词。

确认当前分支与文档状态后，请给出本特性的开发计划与首批工单。
```

---

## 4. 特性合并回 `main` 的标准收尾流程

当 `FEAT-00` 完成最终验收（全量测试与构建全绿）后，切回 `MAIN-00` 或在终端执行：

```powershell
git checkout main
git merge --no-ff feat/<feature-slug> -m "feat: merge <feature-slug> into main"
git tag -a v2.x.0 -m "Release <特性名>"
git push origin main --tags
```

合并完成后：关闭临时加开的 `CODEX-02`（如有），在常驻 `FEAT-00` 执行 `/compact`、在 `CODEX-01` 清空/压缩上下文，即可无缝进入下一个特性。
