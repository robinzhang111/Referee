# GRD-WO-001 交付报告

## 改动文件

- `backend/app/agent/tools.py` 通过媒体服务解析文件，用 FFmpeg 计算相邻灰度帧平均绝对差，均匀编码最多 8 张 320 px 宽概览图，并按归一化接触框生成宽度上限 480 px 的 JPEG 特写。
- `backend/app/agent/runner.py` 在同轮工具回复之后发送最多 8 张低细节图片。工具文本与追踪摘要保留图片数量和字节数，过滤模型回传的 JPEG 数据。每张概览图估算增加 85 tokens，特写增加 170 tokens。
- `tests/test_agent_real_video_tools.py` 新增 5 项用例，覆盖合成视频动静段、JPEG、裁剪、缺文件回退、多工具报文、图片上限与追踪脱敏。
- `docs/features/hardcore-grounding/reports/GRD_WO_001_REPORT.md` 为本报告。

## 实测命令与结果

在 `backend/` 使用项目虚拟环境 Python 3.14.3 执行。

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider ..\tests\test_agent_real_video_tools.py ..\tests\test_agent_runtime.py ..\tests\test_eval_harness_evolve.py --tb=short
git diff --check
```

依赖检查通过。既有 37 项与新增 5 项共 42 项通过，0 失败、0 跳过。Starlette TestClient 产生 1 条弃用警告。差异格式检查通过。

## 契约与验证边界

缺少可解析视频时保留确定性模拟结果。已定位视频但解码失败时返回 `FFMPEG_ERROR`。概览帧按原采样顺序与含 `jpeg_bytes` 的记录对应。每轮按工具顺序发送前 8 张，估算按实际生成张数计。测试使用临时目录中的合成 MP4 和注入的 HTTP 发送函数，覆盖请求报文与落盘追踪。尚未调用线上 VLM 或评测真实比赛判罚。

## 遗留阻塞项

无。
