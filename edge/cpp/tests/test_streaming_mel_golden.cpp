#include "edge/streaming_mel.hpp"
#include <gtest/gtest.h>
#include <cmath>
#include <cstdlib>
#include <filesystem>
#include <fstream>

namespace {
const auto* root = std::getenv("EDGE_GOLDEN_DIR");
const std::filesystem::path golden(root ? root : EDGE_DEFAULT_GOLDEN);

std::vector<float> Load(const std::filesystem::path& path, size_t count) {
    std::ifstream file(path, std::ios::binary);
    std::vector<float> values(count);
    if (!file.read(reinterpret_cast<char*>(values.data()), count * sizeof(float)) || file.peek() != EOF)
        throw std::runtime_error(path.string());
    return values;
}

float Error(float current, float a, float b) {
    return std::isfinite(a - b) ? std::max(current, std::abs(a - b)) : INFINITY;
}

TEST(Mel, Tables) {
    edge::StreamingMelExtractor mel;
    const auto window = Load(golden / "hann_window.f32", 512);
    const auto bank = Load(golden / "mel_filterbank.f32", 128 * 257);
    float hann = 0, weights = 0;
    for (size_t i = 0; i < window.size(); ++i)
        hann = Error(hann, mel.HannWindow()[i], window[i]);
    for (size_t i = 0; i < bank.size(); ++i)
        weights = Error(weights, mel.MelFilterbank()[i], bank[i]);
    std::cout << "hann " << hann << " bank " << weights << '\n';
    EXPECT_LT(hann, 1e-5);
    EXPECT_LT(weights, 1e-5);
}

TEST(Mel, Golden) {
    edge::StreamingMelExtractor mel;
    for (auto name : {"silence", "tone_3200hz_noisy", "multi_burst_snr0"}) {
        const auto dir = golden / "cases" / name;
        const auto pcm = Load(dir / "pcm.f32", 160000);
        const auto ref = Load(dir / "mel.f32", 128000);
        std::vector<float> offline(ref.size()), stream(ref.size());
        mel.ExtractChunk(pcm.data(), pcm.size(), offline.data());
        float error = 0;
        for (size_t i = 0; i < ref.size(); ++i) error = Error(error, offline[i], ref[i]);
        EXPECT_LT(error, 1e-4);
        for (size_t block : {160, 512}) {
            size_t frames = 0;
            for (size_t i = 0; i < pcm.size(); i += block)
                frames += mel.PushSamples(pcm.data() + i, std::min(block, pcm.size() - i),
                                          stream.data() + frames * 128, 1000 - frames);
            ASSERT_EQ(frames, 999u);
            frames += mel.Flush(stream.data() + frames * 128, 1000 - frames);
            ASSERT_EQ(frames, 1000u);
            float full = 0, middle = 0;
            for (size_t t = 0; t < frames; ++t) {
                for (size_t band = 0; band < 128; ++band) {
                    const auto value = stream[t * 128 + band];
                    full = Error(full, value, ref[band * frames + t]);
                    if (t >= 2 && t <= 997)
                        middle = Error(middle, value, offline[band * frames + t]);
                }
            }
            std::cout << name << " block " << block << " offline " << error
                      << " stream " << full << " middle vs offline " << middle << '\n';
            EXPECT_LT(full, 1e-4);
            EXPECT_LT(middle, 1e-4);
        }
    }
}
} // namespace
