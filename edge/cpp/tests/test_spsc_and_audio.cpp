#include "edge/audio_source.hpp"
#include "edge/spsc_ring_buffer.hpp"
#include <gtest/gtest.h>
#include <cmath>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <thread>

using namespace edge;

TEST(Ring, Wrap) {
    SpscRingBuffer<int> ring(3);
    int src[] = {1,2,3,4,5}, dst[4];
    EXPECT_EQ(ring.Capacity(), 4u);
    EXPECT_FALSE(ring.Pop(dst));
    EXPECT_EQ(ring.PushBulk(src, 5), 4u);
    EXPECT_FALSE(ring.Push(5));
    EXPECT_EQ(ring.PopBulk(dst, 3), 3u);
    EXPECT_EQ(ring.PushBulk(src, 4), 3u);
    EXPECT_EQ(ring.AvailableWrite(), 0u);
    EXPECT_EQ(ring.PopBulk(dst, 4), 4u);
    EXPECT_EQ(std::vector<int>(dst, dst + 4), (std::vector<int>{4,1,2,3}));
}

TEST(Ring, Million) {
    SpscRingBuffer<int> ring(1024);
    std::thread writer([&] {
        for (int i = 0; i < 1000000; ++i)
            while (!ring.Push(i)) std::this_thread::yield();
    });
    int errors = 0;
    for (int i = 0; i < 1000000; ++i) {
        int value;
        while (!ring.Pop(value)) std::this_thread::yield();
        if (value != i) ++errors;
    }
    writer.join();
    EXPECT_EQ(errors, 0);
    EXPECT_EQ(ring.AvailableRead(), 0u);
}

TEST(Audio, GoldenWave) {
    const auto* root = std::getenv("EDGE_GOLDEN_DIR");
    auto dir = std::filesystem::path(root ? root : EDGE_DEFAULT_GOLDEN) / "cases/tone_3200hz_noisy";
    WavAudioSource source((dir / "pcm.wav").string());
    ASSERT_TRUE(source.Open());
    EXPECT_EQ(source.SampleRate(), 16000);
    std::ifstream ref(dir / "pcm.f32", std::ios::binary);
    float chunk[512], expected[512], error = 0;
    int64_t stamp = 0, prev = 0;
    size_t total = 0;
    while (auto count = source.Read(chunk, 512, &stamp)) {
        ASSERT_GT(stamp, prev);
        prev = stamp;
        ASSERT_TRUE(ref.read(reinterpret_cast<char*>(expected), count * sizeof(float)));
        for (size_t i = 0; i < count; ++i)
            error = std::max(error, std::abs(chunk[i] - expected[i]));
        total += count;
    }
    EXPECT_EQ(total, 160000u);
    std::cout << "PCM error " << error << '\n';
    EXPECT_LT(error, 1.f / 32768 + 1e-6f);
    source.Close();
}
