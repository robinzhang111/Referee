#pragma once
#include <cstddef>
#include <cstdint>

namespace edge {
struct FrontendGateConfig {
    bool enabled = true;
    int sample_rate = 16000;
    float highpass_hz = 1500.f;
    float rms_threshold = 0.005f;
    int hangover_frames = 20;
};

class FrontendGate {
public:
    explicit FrontendGate(FrontendGateConfig config = {});
    bool ProcessFrame(const float* pcm, size_t len, float* out_filtered);
    void SetEnabled(bool enabled) { config_.enabled = enabled; }
    uint64_t TotalFrames() const { return total_; }
    uint64_t SkippedFrames() const { return skipped_; }
    double SkipRatio() const { return total_ ? double(skipped_) / total_ : 0; }
private:
    FrontendGateConfig config_;
    float b0_, a1_, a2_, z1_ = 0, z2_ = 0;
    int remaining_ = 0;
    uint64_t total_ = 0, skipped_ = 0;
};
} // namespace edge
