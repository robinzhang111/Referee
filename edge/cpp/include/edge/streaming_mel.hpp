#pragma once
#include <cstddef>

namespace edge {
class StreamingMelExtractor {
public:
    StreamingMelExtractor();
    const float* HannWindow() const { return window_; }
    const float* MelFilterbank() const { return bank_; }
    // Offline [128, ceil((n-1)/160)]. Independent of stream state.
    void ExtractChunk(const float* pcm, size_t n, float* out_b1ft) const;
    // Time-major [frames,128]. Supply room for all ready frames. Overflow throws before consumption.
    size_t PushSamples(const float* pcm, size_t n, float* frames, size_t max_frames);
    size_t Flush(float* frames, size_t max_frames);
    void Reset();
private:
    void Frame(const float* ring, size_t length, size_t center, float* dst, size_t stride) const;
    float window_[512]{};
    float bank_[128 * 257]{};
    int first_[128]{}, last_[128]{};
    float ring_[512]{};
    float prev_sample_ = 0;
    bool started_ = false;
    size_t length_ = 0, center_ = 0;
};
} // namespace edge
