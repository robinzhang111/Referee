#include "edge/media/event_recorder.hpp"
#include <gtest/gtest.h>
#include <fstream>
#include <future>
#include <iostream>

using namespace edge::media;
namespace fs = std::filesystem;

namespace {
struct Recorder : testing::Test {
    fs::path dir = fs::temp_directory_path() / ("edge-recorder-" +
        std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
    AlignedClipSnapshot clip;
    void SetUp() override {
        MockH264VideoSource source;
        ASSERT_TRUE(source.Open());
        for (int i = 0; i < 30; ++i) {
            EncodedPacket pkt;
            ASSERT_TRUE(source.ReadPacket(pkt));
            clip.video.push_back(std::move(pkt));
        }
        clip.audio.push_back({MediaTrack::kAudioPcm16, std::vector<uint8_t>(32000)});
        clip.clip_end_monotonic_ns = 1000000000;
        clip.idr_aligned_pre_sec = .5;
    }
    void TearDown() override { fs::remove_all(dir); }
};

class BlockedRemuxer : public IMp4Remuxer {
public:
    std::promise<void> entered, release;
    int calls = 0;
    bool Remux(const AlignedClipSnapshot&, const std::string& path, double* ms, std::string*) override {
        if (!calls++) {
            entered.set_value();
            release.get_future().wait();
        }
        *ms = calls * 10;
        std::ofstream(path) << "test";
        return true;
    }
    const char* BackendName() const override { return "mock"; }
};

TEST_F(Recorder, Backpressure) {
    auto fake = std::make_unique<BlockedRemuxer>();
    auto ptr = fake.get();
    AsyncEventRecorder writer(dir, std::move(fake), 1);
    ASSERT_TRUE(writer.Enqueue({"one", {}}, clip));
    ptr->entered.get_future().wait();
    EXPECT_TRUE(writer.Enqueue({"two", {}}, clip));
    EXPECT_FALSE(writer.Enqueue({"three", {}}, clip));
    ptr->release.set_value();
    writer.Stop(true);
    EXPECT_EQ(writer.DroppedEvents(), 1u);
    EXPECT_EQ(writer.CompletedEvents(), 2u);
    EXPECT_EQ(writer.MeanRemuxMs(), 15);
    EXPECT_EQ(writer.P95RemuxMs(), 20);
    EXPECT_TRUE(fs::exists(dir / "two.json"));
    EXPECT_FALSE(fs::exists(dir / "three.json"));
}

TEST_F(Recorder, Failure) {
    AsyncEventRecorder writer(dir, std::make_unique<FfmpegCliRemuxer>("missing-edge-ffmpeg"));
    ASSERT_TRUE(writer.Enqueue({"bad", {}}, clip));
    writer.Stop();
    EXPECT_EQ(writer.FailedEvents(), 1u);
    EXPECT_TRUE(fs::is_empty(dir));
    EXPECT_FALSE(writer.Enqueue({"late", {}}, clip));
}

#ifdef EDGE_ENABLE_AVFORMAT
TEST_F(Recorder, NativeMp4) {
    AvFormatRemuxer native;
    std::string error;
    double elapsed = 0;
    fs::create_directories(dir);
    auto path = dir / "native.mp4";
    ASSERT_TRUE(native.Remux(clip, path.u8string(), &elapsed, &error)) << error;
    ASSERT_GT(fs::file_size(path), 0u);
    auto prev = fs::current_path();
    fs::current_path(dir);
    int rc = std::system("ffmpeg -v error -xerror -i native.mp4 -f null -");
    fs::current_path(prev);
    EXPECT_EQ(rc, 0);
}
#endif

TEST_F(Recorder, RealMp4) {
    AsyncEventRecorder writer(dir, std::make_unique<FfmpegCliRemuxer>());
    for (int i = 0; i < 3; ++i)
        EXPECT_TRUE(writer.Enqueue({"real" + std::to_string(i), {500000000, .5, .65, .9f}}, clip));
    writer.Stop(true);
    ASSERT_EQ(writer.CompletedEvents(), 3u);
    EXPECT_EQ(writer.FailedEvents(), 0u);
    EXPECT_EQ(writer.DroppedEvents(), 0u);
    EXPECT_GT(writer.MeanRemuxMs(), 0);
    std::cout << "mean=" << writer.MeanRemuxMs() << " p95=" << writer.P95RemuxMs() << '\n';
    ASSERT_GT(fs::file_size(dir / "real0.mp4"), 0u);
    std::ifstream file(dir / "real0.json");
    std::string json;
    std::getline(file, json);
    for (auto key : {"schema_version", "event_id", "trigger_monotonic_ns", "onset_sec", "end_sec",
                     "peak_prob", "clip_start_monotonic_ns", "clip_end_monotonic_ns",
                     "idr_aligned_pre_sec", "av_skew_ms", "remux_elapsed_ms", "mp4_file",
                     "video_packets", "audio_packets", "remux_backend"})
        EXPECT_NE(json.find(std::string("\"") + key + "\":"), std::string::npos) << key;
    auto prev = fs::current_path();
    fs::current_path(dir);
    int rc = std::system("ffprobe -v error -show_entries stream=codec_name -of csv=p=0 real0.mp4 > streams.txt");
    fs::current_path(prev);
    ASSERT_EQ(rc, 0);
    std::ifstream streams(dir / "streams.txt");
    std::string codec;
    streams >> codec;
    EXPECT_EQ(codec, "h264");
    streams >> codec;
    EXPECT_EQ(codec, "aac");
}
}
