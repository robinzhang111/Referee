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
    void Transform(float* signal, float* real, float* imag);

    Mode mode_;
    FrontendGate highpass_;
    float gain_ = 1;
    float history_[512]{}, ola_[512]{}, window_[512]{}, norm_[160]{};
    float tail_[257]{}, frame_[512], real_[512], imag_[512], even_[257], odd_[257];
    double power_[257], probe_[257], cosine_[257], sine_[257];
};
} // namespace edge
