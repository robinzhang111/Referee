# GRD-WO-001：多模态 Agent 真实 FFmpeg 视频抽帧、帧差运动能量与局部接触区裁剪

- **所属分支**：`feat/hardcore-grounding`
- **承接窗口**：Codex `GRD-01`
- **独占写边界**：
  - `backend/app/agent/tools.py`
  - `backend/app/agent/runner.py`
  - `tests/test_agent_real_video_tools.py`（新增）
  - `docs/features/hardcore-grounding/reports/GRD_WO_001_REPORT.md`（交付报告）
  - **严禁触碰**：`frontend/`、`edge/`、`tests/test_agent_runtime.py`、`tests/test_eval_harness_evolve.py` 及其他目录（所有既有 37 项 Agent/Harness 单测必须 100% 保持零破坏通过）。

---

## 1. 背景与目标
当前 `backend/app/agent/tools.py` 中的 `sample_frames` 和 `zoom_contact_region` 仅返回算术模拟元数据（`source="mock"`），未真正从磁盘视频抽帧或裁剪图像喂给 VLM。本工单将其升级为**真实 FFmpeg 视频抽帧 + 像素帧差运动打分 + 归一化 `bbox` 局部高清 JPEG Base64 裁剪**，并注入 OpenAI-Compatible 多模态 `image_url` 消息，同时对无磁盘视频的内置基准样本（如 `demo-1`）保持平滑离线回退。

---

## 2. 冻结契约与实现要求

### 2.1 真实媒体路径解析与回退规则（`tools.py`）
- 当 `db is not None` 且 `settings is not None` 时，查询 `db.get(MediaFile, media_id)` 并通过 `media_service.resolve_media_path(settings, media)`（捕获 `HTTPException` / `OSError`）解析真实磁盘视频文件（且 `media.media_type == "video"` 且文件存在）：
  - **命中真实视频（`source="ffmpeg"`）**：执行下述真实 FFmpeg 抽帧/裁剪；
  - **未命中真实视频（如 `demo-1` 或 `db is None`）**：保持现有确定性离线回退（`source="mock"`），确保既有离线评测集单测 100% 兼容。

### 2.2 `sample_frames` 真实抽帧与帧差运动打分
- 使用 `find_executable("ffmpeg")` 在 `[start_sec, end_sec]` 区间按 `fps` 抽帧（为控制视觉 Token 与延迟，单次真实编码 JPEG 最多均匀选取 `max_encoded_frames = 8` 张关键概览帧，缩放宽度至 `320` 像素 `-vf fps=...,scale=320:-2`）：
  1. **真实帧间运动能量 `motion_score`**：通过轻量灰度裸帧管道（如 `64x36` `rawvideo` `gray`）计算相邻采样帧的平均绝对像素差并归一化到 `[0, 1]`（首帧与次帧对齐或置 `0.0`），替换假三角公式；
  2. **编码概览图**：将抽出的概览帧编码为受控体积 JPEG（单张通常 `< 20 KB`），转为 `data:image/jpeg;base64,...` 放入返回 `data["image_data_urls"]`（仅内部供 `_vlm` 组装多模态消息，参见 2.4 Trace 脱敏要求），同时在 `frames[i]` 记录真实 `width`、`height`、`jpeg_bytes`、`motion_score` 与 `source="ffmpeg"`。

### 2.3 `zoom_contact_region` 真实 `bbox` 局部裁剪
- 对真实视频在 `time_sec`（裁剪到 `[0, duration_sec]` 合法范围内）使用 FFmpeg `-ss` 快定位抽取单帧，并按归一化 `bbox = [x1, y1, x2, y2]` 使用 FFmpeg `crop=iw*{w}:ih*{h}:iw*{x1}:ih*{y1},scale='min(480,iw)':-2` 裁剪出接触区局部特写 JPEG：
  - 返回 `source="ffmpeg"`、`crop_width`、`crop_height`、`jpeg_bytes`，并在 `data["image_data_urls"]` 中放入 `[ "data:image/jpeg;base64,..." ]`。

### 2.4 `_vlm` 多模态消息组装与 Trace 防膨胀（`runner.py`）
1. **Trace 与 `role="tool"` JSON 防膨胀**：
   - 在写入 `role="tool"` 文本 JSON 及 `TraceStore` 前，将 `result["data"]` 中的大体积 `image_data_urls` 剥离（仅保留 `image_count: len(urls)` 与 `jpeg_bytes`），**严禁把 Base64 原串写入 `traces.jsonl`**。
   - Token 估算同步计入真实视觉帧开销（例如每张概览图 `+85` tokens，局部特写图 `+170` tokens，仅在 `source == "ffmpeg"` 时累加，保持 `source == "mock"` 时既有估算公式不变以免影响旧单测断言）。
2. **多模态 `image_url` 消息注入**：
   - 在 `_vlm` 工具循环中，当某轮工具调用产生了非空 `image_data_urls` 时，在所有 `role="tool"` 消息追加完毕后，追加一条 `role="user"` 多模态视觉观察消息：
     ```python
     {
         "role": "user",
         "content": [
             {"type": "text", "text": f"工具 {names} 返回的实拍视频帧（共 {len(images)} 张）："},
             *[{"type": "image_url", "image_url": {"url": u, "detail": "low"}} for u in images[:8]],
         ],
     }
     ```
   - 更新 `_vlm` system prompt，明确告知模型结合实拍视频帧与检索到的 FIBA 条款进行起止点定界与判罚归因。

---

## 3. 测试与验收标准
1. 新增 `tests/test_agent_real_video_tools.py`（全部 `tmp_path` 隔离）：
   - 用 FFmpeg 生成一段前半段静止、后半段高动态运动的合成测试 MP4 并入库 `MediaFile`；
   - 验证 `sample_frames` 返回 `source == "ffmpeg"`，产出的 `image_data_urls` 解码后确为合法 JPEG（校验 SOI `0xFFD8` / EOI `0xFFD9`），且运动段的 `motion_score` 显著高于静止段；
   - 验证 `zoom_contact_region` 返回 `source == "ffmpeg"`，裁剪生成合法 JPEG Base64 且尺寸合法；
   - 注入自定义 `http_send` 跑 `run_agent_analysis(..., backend_mode="vlm")`，断言发往 VLM 的请求报文中确实包含 `type == "image_url"` 的 `data:image/jpeg;base64,...` 实拍帧，且落盘的 `traces.jsonl` 中**不含** `data:image/jpeg;base64` 长串！
2. 在 `backend/` 下运行 `.\.venv\Scripts\python.exe -m pip check` 及 `.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider ..\tests\test_agent_real_video_tools.py ..\tests\test_agent_runtime.py ..\tests\test_eval_harness_evolve.py` 全绿；
3. 输出精简交付报告 `docs/features/hardcore-grounding/reports/GRD_WO_001_REPORT.md` 与交接卡片。
