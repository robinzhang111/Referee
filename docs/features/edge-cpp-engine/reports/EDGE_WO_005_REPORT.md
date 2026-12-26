# EDGE-WO-005 交付报告

## 文件

- edge/cpp/include/edge/media/{video_source,gop_ring_buffer,monotonic_aligner}.hpp
- edge/cpp/src/media/{mock_h264_source,mpp_video_source,gop_ring_buffer,monotonic_aligner}.cpp
- edge/cpp/tests/test_media_gop_and_sync.cpp、edge/cpp/CMakeLists.txt（尾部追加）及本报告。

## HOST 验证

CLion 2026.1 MinGW、CMake、Ninja。$build 为 Windows 用户临时目录下的 edge03-host-1225/host，$gtest 指向前一阶段临时目录中的 GoogleTest 源码。

```powershell
cmake -S edge/cpp -B $build -G Ninja -DBUILD_TARGET=HOST -DCMAKE_BUILD_TYPE=Release "-DEDGE_GTEST_DIR=$gtest"
cmake --build $build -j 6
ctest --test-dir $build --output-on-failure
& "$build/edge_tests.exe" --gtest_filter=Media.Budget
```

13/13 通过。30 秒、30 fps、每 30 帧一组、每包 33333 B（约 8 Mbit/s），900 次推入逐次检查 IDR 头和整组淘汰。压缩载荷峰值 10,033,233 B，预算 12,582,912 B，最终保留 10 GOP、9.96667 秒，淘汰 20 GOP。此值只计环中载荷。另以 4 B 预算强制触发字节淘汰。对齐测试 T=5.5 秒、前 3 秒后 1 秒，首 IDR=2 秒，视频 46 包，实际前滚 3.5 秒，音频滞后 12 ms。

## 边界及阻塞

- 单个 GOP 自身超预算时丢弃整组，等下一 IDR 恢复，以保证硬上限。快照在锁内取引用，锁外复制载荷。
- Mock 内置 160×96 灰场和 P 跳块，本地裸流按起始码与首切片拆分，帧率和尺寸由调用方提供。
- MPP 由板端提供带单调微秒 PTS 的 NV12 DMA 帧回调。HOST 未启用 MPP，SDK 编译和实体编码待板验。

## ✅ 本窗口任务已完成 · 下一步指引

EDGE-03 接续 WO-006，用 AlignedClipSnapshot 验证无损封装与事件回流。
