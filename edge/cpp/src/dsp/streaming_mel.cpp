#include "edge/streaming_mel.hpp"
#include "fft512.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace edge {
namespace {
const Fft512 fft;
size_t Reflect(ptrdiff_t index, size_t length) {
    if (length <= 1) return 0;
    size_t x = index < 0 ? -index : index;
    if (x < length) return x;
    const size_t period = 2 * (length - 1);
    x %= period;
    return std::min(x, period - x);
}
}

StreamingMelExtractor::StreamingMelExtractor() {
    for (int i = 0; i < 400; ++i)
        window_[56 + i] = float(0.5 - 0.5 * std::cos(2 * std::acos(-1.) * i / 399));
    const float step = float(1127.0 * std::log(11.) / 129);
    for (int band = 0; band < 128; ++band) {
        const float left = band * step, mid = (band + 1) * step, right = (band + 2) * step;
        first_[band] = 257;
        for (int k = 0; k < 256; ++k) {
            // Phase 1 rounds the log argument and the logarithm separately.
            const float mel = 1127.f * float(std::log(double(1.f + k * 31.25f / 700.f)));
            const float weight = std::min((mel - left) / (mid - left), (right - mel) / (right - mid));
            if (weight > 0) {
                bank_[band * 257 + k] = weight;
                first_[band] = std::min(first_[band], k);
                last_[band] = k + 1;
            }
        }
    }
}

void StreamingMelExtractor::Frame(const float* ring, size_t length, size_t center,
                                  float* dst, size_t stride) const {
    float input[512]{};
    for (int i = 56; i < 456; ++i) {
        const size_t index = Reflect(ptrdiff_t(center) + i - 256, length);
        input[i] = window_[i] * ring[index % 512];
    }
    double power[257];
    fft.Power(input, power);
    for (int band = 0; band < 128; ++band) {
        double energy = 0;
        for (int k = first_[band]; k < last_[band]; ++k)
            energy += bank_[band * 257 + k] * power[k];
        dst[band * stride] = float((std::log(std::max(energy, 1e-7)) + 4.5) / 5.);
    }
}

void StreamingMelExtractor::ExtractChunk(const float* pcm, size_t n, float* out) const {
    if (n < 2) return;
    const size_t frames = 1 + (n - 2) / 160;
    float ring[512];
    size_t filled = 0;
    for (size_t t = 0; t < frames; ++t) {
        const auto stop = std::min(n - 1, t * 160 + 257);
        while (filled < stop) {
            ring[filled % 512] = pcm[filled + 1] - 0.97f * pcm[filled];
            ++filled;
        }
        Frame(ring, n - 1, t * 160, out + t, frames);
    }
}

size_t StreamingMelExtractor::PushSamples(const float* pcm, size_t n, float* frames, size_t capacity) {
    size_t count = 0;
    if (!n) return 0;
    const size_t total = length_ + n - (started_ ? 0 : 1);
    if (total > center_ + 256 && (total - center_ - 257) / 160 >= capacity)
        throw std::length_error("Mel frame capacity");
    if (!started_) {
        prev_sample_ = *pcm++;
        --n;
        started_ = true;
    }
    for (size_t i = 0; i < n; ++i) {
        ring_[length_ % 512] = pcm[i] - 0.97f * prev_sample_;
        prev_sample_ = pcm[i];
        if (++length_ == center_ + 257) {
            Frame(ring_, length_, center_, frames + count * 128, 1);
            ++count;
            center_ += 160;
        }
    }
    return count;
}

size_t StreamingMelExtractor::Flush(float* frames, size_t capacity) {
    size_t count = 0;
    while (center_ < length_ && count < capacity) {
        Frame(ring_, length_, center_, frames + count * 128, 1);
        ++count;
        center_ += 160;
    }
    if (center_ >= length_) Reset();
    return count;
}

void StreamingMelExtractor::Reset() {
    started_ = false;
    length_ = center_ = 0;
}
} // namespace edge
