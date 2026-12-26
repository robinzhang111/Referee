#include "edge/frontend_gate.hpp"
#include <cmath>
#include <stdexcept>

namespace edge {
FrontendGate::FrontendGate(FrontendGateConfig config) : config_(config) {
    if (!(config.highpass_hz > 0 && config.highpass_hz < config.sample_rate * .5f) ||
        !(config.rms_threshold >= 0) || config.hangover_frames < 0)
        throw std::invalid_argument("invalid gate parameters");
    // Second-order Butterworth high-pass, transposed direct form II.
    const double k = std::tan(std::acos(-1.) * config.highpass_hz / config.sample_rate);
    const double gain = 1 / (1 + std::sqrt(2.) * k + k * k);
    b0_ = float(gain);
    a1_ = float(2 * (k * k - 1) * gain);
    a2_ = float((1 - std::sqrt(2.) * k + k * k) * gain);
}

bool FrontendGate::ProcessFrame(const float* pcm, size_t len, float* filtered) {
    double power = 0;
    for (size_t i = 0; i < len; ++i) {
        const float x = b0_ * pcm[i];
        const float y = x + z1_;
        z1_ = z2_ - 2 * x - a1_ * y;
        z2_ = x - a2_ * y;
        filtered[i] = y;
        power += y * y;
    }
    ++total_;
    if (len && std::sqrt(power / len) >= config_.rms_threshold)
        remaining_ = config_.hangover_frames;
    else if (remaining_ > 0)
        --remaining_;
    else if (config_.enabled) {
        ++skipped_;
        return false;
    }
    return true;
}
} // namespace edge
