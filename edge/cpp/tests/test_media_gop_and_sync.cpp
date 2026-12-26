#include "edge/media/monotonic_aligner.hpp"
#include <gtest/gtest.h>
#include <filesystem>
#include <fstream>
#include <iostream>

using namespace edge::media;

TEST(Media, AnnexB) {
    MockH264VideoSource src(25, 3);
    ASSERT_TRUE(src.Open());
    auto path = std::filesystem::temp_directory_path() / "edge-media-test.h264";
    std::ofstream file(path, std::ios::binary);
    std::vector<EncodedPacket> frames;
    for (int i = 0; i < 6; ++i) {
        EncodedPacket pkt;
        ASSERT_TRUE(src.ReadPacket(pkt));
        EXPECT_EQ(pkt.monotonic_ns, i * 40000000LL);
        EXPECT_EQ(pkt.is_keyframe, i % 3 == 0);
        std::vector<int> types;
        auto& d = pkt.data;
        for (size_t j = 3; j < d.size(); ++j)
            if (!d[j-3] && !d[j-2] && d[j-1] == 1) types.push_back(d[j] & 31);
        EXPECT_EQ(types, pkt.is_keyframe ? std::vector<int>({7,8,5}) : std::vector<int>{1});
        file.write(reinterpret_cast<const char*>(d.data()), d.size());
        frames.push_back(pkt);
    }
    file.close();
    MockH264VideoSource replay(25, 3, 0, path.string());
    ASSERT_TRUE(replay.Open());
    EncodedPacket pkt;
    for (auto& f : frames) {
        ASSERT_TRUE(replay.ReadPacket(pkt));
        EXPECT_EQ(pkt.data, f.data);
        EXPECT_EQ(pkt.is_keyframe, f.is_keyframe);
    }
    EXPECT_FALSE(replay.ReadPacket(pkt));
    std::filesystem::remove(path);
}

TEST(Media, Budget) {
    MockH264VideoSource src(30, 30, 33333);
    ASSERT_TRUE(src.Open());
    GopRingBuffer ring;
    size_t peak = 0;
    std::vector<EncodedPacket> out;
    for (int i = 0; i < 900; ++i) {
        EncodedPacket pkt;
        ASSERT_TRUE(src.ReadPacket(pkt));
        ring.Push(std::move(pkt));
        peak = std::max(peak, ring.CurrentBytes());
        ASSERT_LE(peak, 12u * 1024 * 1024);
        ASSERT_LE(ring.SpanSec(), 10.);
        ASSERT_EQ(ring.PacketCount() + ring.DroppedGops() * 30, i + 1);
        auto head = int64_t(ring.DroppedGops()) * 1000000000;
        ASSERT_TRUE(ring.ExtractWindow(0, head, out));
        ASSERT_TRUE(out.front().is_keyframe);
        ASSERT_EQ(out.front().monotonic_ns, head);
    }
    std::cout << "peak=" << peak << " dropped=" << ring.DroppedGops()
              << " retained=" << ring.GopCount() << " span=" << ring.SpanSec() << '\n';
}

TEST(Media, ByteEviction) {
    GopRingBuffer ring({10., 4});
    EncodedPacket p{MediaTrack::kVideoH264, {1,2}};
    ring.Push(p);
    EXPECT_EQ(ring.PacketCount(), 0u);
    p.is_keyframe = true;
    ring.Push(p);
    p.is_keyframe = false;
    ring.Push(p);
    p.is_keyframe = true;
    ring.Push(p);
    EXPECT_EQ(ring.CurrentBytes(), 2u);
    EXPECT_EQ(ring.DroppedGops(), 1u);
    p.data.resize(5);
    ring.Push(p);
    EXPECT_EQ(ring.CurrentBytes(), 0u);
}

TEST(Media, Sync) {
    GopRingBuffer video;
    AudioPacketRingBuffer audio;
    MockH264VideoSource src(10, 10);
    ASSERT_TRUE(src.Open());
    for (int i = 0; i < 100; ++i) {
        EncodedPacket pkt;
        ASSERT_TRUE(src.ReadPacket(pkt));
        audio.Push({MediaTrack::kAudioPcm16, {0,0}, pkt.monotonic_ns + 12000000});
        video.Push(std::move(pkt));
    }
    AlignedClipSnapshot clip;
    MonotonicEventAligner aligner(video, audio);
    ASSERT_TRUE(aligner.AlignForTrigger({5500000000LL}, 3., 1., clip));
    ASSERT_EQ(clip.video.size(), 46u);
    EXPECT_TRUE(clip.video.front().is_keyframe);
    EXPECT_EQ(clip.video.back().monotonic_ns, 6500000000LL);
    EXPECT_DOUBLE_EQ(clip.idr_aligned_pre_sec, 3.5);
    EXPECT_DOUBLE_EQ(clip.av_skew_ms, 12.);
    EXPECT_EQ(clip.audio.size(), 45u);
}
