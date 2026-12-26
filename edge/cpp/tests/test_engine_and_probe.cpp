#include "edge/inference_engine.hpp"
#include "edge/perf_probe.hpp"
#include "edge/streaming_mel.hpp"
#include "edge/trigger_fsm.hpp"
#include <gtest/gtest.h>
#include <chrono>
#include <cmath>
#include <cstdlib>
#include <fstream>
#include <iterator>

using namespace edge;
namespace fs = std::filesystem;

TEST(Engine, MockAndProbe) {
    MockInferenceEngine engine;
    EngineConfig config;
    config.mock_logits.assign(kLogitsSize, -5);
    std::fill_n(config.mock_logits.begin() + 2, 3, 5);
    ASSERT_TRUE(engine.Init(config));
    std::vector<float> mel(kMelSize), logits(kLogitsSize);
    EXPECT_FALSE(engine.Infer(mel.data(), 1, logits.data(), logits.size()));
    ASSERT_TRUE(engine.Infer(mel.data(), mel.size(), logits.data(), logits.size()));
    HysteresisTriggerFsm fsm;
    std::vector<TriggerEvent> events;
    events.reserve(250);
    for (size_t i = 0; i < logits.size(); ++i)
        fsm.Update(i * .04, i * 40000000LL, 1.f / (1 + std::exp(-logits[i])), events);
    fsm.Flush(events);
    ASSERT_EQ(events.size(), 1u);
    EXPECT_DOUBLE_EQ(events[0].onset_sec, .08);

    PerfProbe probe(100);
    for (int i = 100; i > 0; --i) probe.Record(i * 1000, .1, true);
    auto stats = probe.Summary(engine.BackendName(), false, 0);
    EXPECT_EQ(stats.mean_ms, 50.5);
    EXPECT_EQ(stats.p50_ms, 50);
    EXPECT_EQ(stats.p95_ms, 95);
    EXPECT_EQ(stats.p99_ms, 99);
    EXPECT_NEAR(stats.rtf, .505, 1e-9);
    EXPECT_GT(stats.rss_kb, 0u);
    PerfProbe quiet(1);
    quiet.Record(0, 10, false);
    const auto dir = fs::temp_directory_path() / ("edge-perf-" +
        std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
    PerfProbe::Export(dir, {stats, quiet.Summary("mock", true, 1)});
    for (auto file : {"perf_report.json", "perf_report.md"}) {
        std::ifstream stream(dir / file);
        std::string data(std::istreambuf_iterator<char>{stream}, {});
        EXPECT_NE(data.find("50.5"), std::string::npos);
        EXPECT_NE(data.find("off"), std::string::npos);
        EXPECT_NE(data.find("on"), std::string::npos);
        stream.close();
        fs::remove(dir / file);
    }
    fs::remove(dir);
}

#ifdef EDGE_ENABLE_ORT
TEST(Engine, OnnxGolden) {
    const auto* root = std::getenv("EDGE_GOLDEN_DIR");
    const auto golden = fs::path(root ? root : EDGE_DEFAULT_GOLDEN);
    OnnxInferenceEngine engine;
    ASSERT_TRUE(engine.Init({(golden.parent_path() / "frame_mn10_mel.onnx").string()}));
    StreamingMelExtractor extractor;
    std::vector<float> pcm(160000), mel(kMelSize), expected(kLogitsSize), logits(kLogitsSize);
    for (auto name : {"silence", "tone_3200hz_noisy", "multi_burst_snr0"}) {
        const auto dir = golden / "cases" / name;
        auto read = [&](const char* file, std::vector<float>& dst) {
            std::ifstream stream(dir / file, std::ios::binary);
            return stream.read(reinterpret_cast<char*>(dst.data()), dst.size() * sizeof(float))
                   && stream.peek() == EOF;
        };
        ASSERT_TRUE(read("logits.f32", expected));
        ASSERT_TRUE(read("pcm.f32", pcm));
        for (bool from_pcm : {false, true}) {
            if (from_pcm) extractor.ExtractChunk(pcm.data(), pcm.size(), mel.data());
            else ASSERT_TRUE(read("mel.f32", mel));
            ASSERT_TRUE(engine.Infer(mel.data(), mel.size(), logits.data(), logits.size()));
            float error = 0;
            for (size_t i = 0; i < logits.size(); ++i) {
                ASSERT_TRUE(std::isfinite(logits[i] - expected[i]));
                error = std::max(error, std::abs(logits[i] - expected[i]));
            }
            std::cout << name << (from_pcm ? " PCM " : " Mel ") << error << '\n';
            EXPECT_LT(error, 1e-4);
        }
    }
}
#endif
