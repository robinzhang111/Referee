#pragma once

#include "edge/frontend_gate.hpp"

namespace edge {
class AudioFrontend {
public:
    enum class Mode { None, Agc, AgcDereverb };
    explicit AudioFrontend(Mode mode);
    void ProcessHop(const float* in_160, float* out_160);

private:
    void Enhance(float* hop);

    Mode mode_;
    FrontendGate highpass_;
    float gain_ = 1;
    float history_[512]{}, ola_[512]{}, window_[512]{}, norm_[160]{};
    static constexpr int delay = 5;
    float delay_ring_[delay][257]{};
    float tail_[257]{}, frame_[512], real_[257], imag_[257];
};
} // namespace edge
