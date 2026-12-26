#include "edge/frontend_gate.hpp"
#include "edge/trigger_fsm.hpp"
#include <gtest/gtest.h>
#include <cmath>

using namespace edge;

TEST(Gate, FilterAndHangover) {
    FrontendGate gate;
    float pcm[160], out[160];
    for (int frame = 0; frame < 24; ++frame) {
        for (int i = 0; i < 160; ++i)
            pcm[i] = .2f * std::sin(2 * std::acos(-1.) * 200 * i / 16000);
        const bool pass = gate.ProcessFrame(pcm, 160, out);
        if (frame > 20) EXPECT_FALSE(pass);
    }
    for (int i = 0; i < 160; ++i)
        pcm[i] = .2f * std::sin(2 * std::acos(-1.) * 3200 * i / 16000) * (1.f - i / 160.f);
    EXPECT_TRUE(gate.ProcessFrame(pcm, 160, out));
    std::fill_n(pcm, 160, 0);
    for (int i = 0; i < 20; ++i) EXPECT_TRUE(gate.ProcessFrame(pcm, 160, out));
    EXPECT_FALSE(gate.ProcessFrame(pcm, 160, out));
    EXPECT_GT(gate.SkipRatio(), 0);
    FrontendGate disabled({false});
    EXPECT_TRUE(disabled.ProcessFrame(pcm, 160, out));
    EXPECT_EQ(disabled.SkippedFrames(), 0u);
    gate.SetEnabled(false);
    EXPECT_TRUE(gate.ProcessFrame(pcm, 160, out));
}

TEST(Fsm, MergeThenFilter) {
    HysteresisTriggerFsm fsm;
    std::vector<TriggerEvent> events;
    events.reserve(3);
    int frame = 0;
    auto feed = [&](float p, int n) {
        for (int i = 0; i < n; ++i) {
            fsm.Update(frame * .04, 1234 + frame * 40000000LL, p, events);
            ++frame;
        }
    };
    feed(.7f, 2);
    feed(.1f, 10);
    EXPECT_TRUE(events.empty());
    feed(.5f, 1);
    feed(.25f, 2);
    feed(.1f, 8);
    feed(.9f, 2);
    feed(0, 10);
    ASSERT_EQ(events.size(), 1u);
    EXPECT_DOUBLE_EQ(events[0].onset_sec, .48);
    EXPECT_NEAR(events[0].end_sec, 1., 1e-10);
    EXPECT_FLOAT_EQ(events[0].peak_prob, .9f);
    EXPECT_EQ(events[0].trigger_monotonic_ns, 1234 + 23 * 40000000LL);
    feed(.8f, 76);
    fsm.Flush(events);
    EXPECT_EQ(events.size(), 1u);
    feed(.6f, 3);
    fsm.Flush(events);
    ASSERT_EQ(events.size(), 2u);
}
