#include "edge/audio_frontend.hpp"
#include <gtest/gtest.h>
#include <algorithm>
#include <array>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iostream>

namespace {
using Mode = edge::AudioFrontend::Mode;
const std::filesystem::path golden(EDGE_FRONTEND_GOLDEN);

void Compare(Mode mode, const char* name) {
    std::ifstream input(golden / "input_pcm.bin", std::ios::binary);
    std::ifstream reference(golden / name, std::ios::binary);
    ASSERT_TRUE(input && reference);
    edge::AudioFrontend frontend(mode);
    float pcm[160], expected[160], actual[160];
    float error = 0;
    for (int frame = 0; frame < 1000; ++frame) {
        ASSERT_TRUE(input.read(reinterpret_cast<char*>(pcm), sizeof pcm));
        ASSERT_TRUE(reference.read(reinterpret_cast<char*>(expected), sizeof expected));
        frontend.ProcessHop(pcm, actual);
        for (int i = 0; i < 160; ++i) {
            const float diff = std::abs(expected[i] - actual[i]);
            ASSERT_TRUE(std::isfinite(diff));
            error = std::max(error, diff);
        }
    }
    EXPECT_EQ(input.peek(), EOF);
    EXPECT_EQ(reference.peek(), EOF);
    std::cout << name << " max_abs_error=" << error << '\n';
    EXPECT_LT(error, 1e-4f);
}

TEST(AudioFrontend, AgcGolden) { Compare(Mode::Agc, "out_agc.bin"); }
TEST(AudioFrontend, DereverbGolden) { Compare(Mode::AgcDereverb, "out_agc_dereverb.bin"); }

TEST(AudioFrontend, LongStream) {
    std::array<float, 160> input{};
    for (int i = 0; i < 160; ++i) input[i] = .3f * std::sin(float(i * std::acos(-1.) * .4));
    for (auto mode : {Mode::None, Mode::Agc, Mode::AgcDereverb}) {
        edge::AudioFrontend frontend(mode);
        std::array<float, 162> output{};
        output.front() = output.back() = 2;
        double steady = 0;
        for (int frame = 0; frame < 10000; ++frame) {
            frontend.ProcessHop(input.data(), output.data() + 1);
            ASSERT_EQ(output.front(), 2);
            ASSERT_EQ(output.back(), 2);
            double energy = 0;
            for (int i = 0; i < 160; ++i) {
                float y = output[i + 1];
                ASSERT_LE(std::abs(y), 1.f);
                if (mode == Mode::None) { ASSERT_EQ(y, input[i]); }
                energy += y * y;
            }
            if (frame == 500) {
                ASSERT_GT(energy, .001);
                steady = energy;
            }
            if (frame > 500) ASSERT_NEAR(energy, steady, .001);
        }
    }
}
} // namespace
