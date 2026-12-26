#include "edge/sliding_window_detector.hpp"
#include "edge/audio_source.hpp"
#include <gtest/gtest.h>
#include <algorithm>
#include <chrono>
#include <cstdlib>
#include <filesystem>
#include <iostream>
#include <stdexcept>

using namespace edge;

TEST(Sliding, SilentAndLimits) {
    MockInferenceEngine engine;
    ASSERT_TRUE(engine.Init({}));
    EXPECT_THROW(SlidingWindowDetector(engine, {.19}), std::invalid_argument);
    EXPECT_THROW(SlidingWindowDetector(engine, {2.01}), std::invalid_argument);
    SlidingWindowDetector detector(engine);
    std::vector<TriggerEvent> events;
    events.reserve(10);
    float pcm[160]{};
    for (int i = 0; i < 1000; ++i) detector.PushAudio(pcm, 160, i * 10000000LL, events);
    detector.Flush(events);
    EXPECT_EQ(detector.InferCount(), 0u);
    EXPECT_EQ(detector.GateSkipRatio(), 1.);
    EXPECT_TRUE(events.empty());
}

namespace {
void ReplayGolden(IInferenceEngine& engine, const char* name, bool short_burst) {
    const auto* env = std::getenv("EDGE_GOLDEN_DIR");
    auto root = std::filesystem::path(env ? env : EDGE_DEFAULT_GOLDEN);
    WavAudioSource wav((root / "cases" / name / "pcm.wav").u8string(), short_burst);
    ASSERT_TRUE(wav.Open());
    SlidingDetectorConfig config;
    // The frozen model scores the synthetic pure tone far below real whistles.
    if (std::string(engine.BackendName()) == "onnx" && short_burst) {
        config.fsm.onset_threshold = .004f;
        config.fsm.offset_threshold = .002f;
    }
    SlidingWindowDetector detector(engine, config);
    std::vector<TriggerEvent> events;
    events.reserve(100);
    int64_t ns;
    float pcm[160];
    size_t frame = 0;
    while (auto n = wav.Read(pcm, 160, &ns)) {
        if (short_burst && (frame < 425 || frame >= 450)) std::fill_n(pcm, n, 0.f);
        ++frame;
        auto before = events.size();
        detector.PushAudio(pcm, n, ns, events);
        if (events.size() != before) {
            auto now = std::chrono::steady_clock::now().time_since_epoch();
            auto emit = short_burst ? std::chrono::duration_cast<std::chrono::nanoseconds>(now).count()
                                 : ns + int64_t(n * 62500);
            auto delay = (emit - events.back().trigger_monotonic_ns) / 1e6;
            std::cout << engine.BackendName() << " onset=" << events.back().onset_sec << " delay=" << delay << '\n';
            EXPECT_GE(delay, 0);
            EXPECT_LT(delay, 1000);
        }
    }
    if (short_burst) {
        ASSERT_EQ(events.size(), 1u) << "expected live trigger before EOF";
        EXPECT_NEAR(events.front().onset_sec, 4.25, .08);
    }
    detector.Flush(events);
    if (!short_burst) {
        // The uncut 10 s continuous tone exceeds the FSM's 3 s duration limit.
        EXPECT_TRUE(events.empty());
        if (std::string(name) != "silence") {
            EXPECT_EQ(detector.InferCount(), 20u);
            return;
        }
        EXPECT_EQ(detector.InferCount(), 0u);
        EXPECT_DOUBLE_EQ(detector.GateSkipRatio(), 1.);
    } else {
        EXPECT_EQ(events.size(), 1u);
        EXPECT_GT(detector.InferCount(), 0u);
    }
}
}

TEST(Sliding, MockGolden) {
    MockInferenceEngine engine;
    ASSERT_TRUE(engine.Init({}));
    ReplayGolden(engine, "silence", false);
    ReplayGolden(engine, "tone_3200hz_noisy", false);
    ReplayGolden(engine, "tone_3200hz_noisy", true);
}

#ifdef EDGE_ENABLE_ORT
TEST(Sliding, OnnxGoldenRealtime) {
    const auto* env = std::getenv("EDGE_GOLDEN_DIR");
    auto root = std::filesystem::path(env ? env : EDGE_DEFAULT_GOLDEN);
    OnnxInferenceEngine engine;
    ASSERT_TRUE(engine.Init({(root.parent_path() / "frame_mn10_mel.onnx").u8string()}));
    ReplayGolden(engine, "silence", false);
    ReplayGolden(engine, "tone_3200hz_noisy", false);
    ReplayGolden(engine, "tone_3200hz_noisy", true);
}
#endif

TEST(Sliding, NonIntegralHopAndFinalCandidate) {
    MockInferenceEngine engine;
    EngineConfig config;
    config.mock_logits.assign(kLogitsSize, -8.f);
    std::fill_n(config.mock_logits.end() - 3, 3, 8.f);
    ASSERT_TRUE(engine.Init(config));
    SlidingDetectorConfig settings;
    settings.hop_sec = .33;
    settings.gate.enabled = false;
    SlidingWindowDetector detector(engine, settings);
    std::vector<TriggerEvent> events;
    events.reserve(16);
    // 33 Mel frames, fed in uneven chunks. EOF contributes one partial 40 ms bin.
    std::vector<float> zeros(33 * 160);
    detector.PushAudio(zeros.data(), 17, 1234, events);
    detector.PushAudio(zeros.data() + 17, zeros.size() - 17, 1234 + 17 * 62500, events);
    detector.Flush(events);
    EXPECT_EQ(detector.InferCount(), 1u);
    ASSERT_EQ(events.size(), 1u);
    EXPECT_EQ(events[0].trigger_monotonic_ns, 1234 + 6 * 40000000LL);
    EXPECT_NEAR(events[0].end_sec, .36, 1e-6);
}
