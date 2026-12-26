#include "edge/audio_frontend.hpp"
#include "fft512.hpp"
#include <algorithm>
#include <cmath>

namespace edge {
namespace {
const Fft512 fft;
constexpr int hop = 160;
constexpr int size = 512;
constexpr int bins = size / 2 + 1;
}

AudioFrontend::AudioFrontend(Mode mode) : mode_(mode) {
    highpass_.SetEnabled(false);  // Filter every sample, ignore the gate decision.
    const double step = 2 * std::acos(-1.) / size;
    for (int i = 0; i < size; ++i) {
        window_[i] = float(.5 - .5 * std::cos(step * i));
        norm_[i % hop] += window_[i] * window_[i];
    }
    for (int k = 0; k < bins; ++k) {
        cosine_[k] = std::cos(step * k);
        sine_[k] = std::sin(step * k);
    }
}

void AudioFrontend::ProcessHop(const float* input, float* output) {
    if (mode_ == Mode::None) {
        if (input != output) std::copy_n(input, hop, output);
        return;
    }
    highpass_.ProcessFrame(input, hop, output);
    float power = 0;
    for (int i = 0; i < hop; ++i) power += output[i] * output[i];
    const float desired = std::min(12.f, .1f / std::max(1e-8f, std::sqrt(power / hop)));
    const float alpha = desired < gain_ ? .60653066f : .95122945f;
    gain_ += (1 - alpha) * (desired - gain_);
    for (int i = 0; i < hop; ++i)
        output[i] = std::clamp(output[i] * gain_, -1.f, 1.f);
    if (mode_ == Mode::AgcDereverb) Enhance(output);
}

// Fft512 exposes only power. Adding an impulse at j gives
// (|X+d*exp(-iwj)|²-|X|²-d²)/(2d) = Re(X)*cos(wj)-Im(X)*sin(wj).
// Probe j=0,1 using the actual rounded increment. DC and Nyquist are real.
void AudioFrontend::Transform(float* signal, float* real, float* imag) {
    fft.Power(signal, power_);
    for (int j = 0; j < 2; ++j) {
        const float saved = signal[j];
        signal[j] += 1;
        const double d = double(signal[j]) - saved;
        fft.Power(signal, probe_);
        signal[j] = saved;
        for (int k = 0; k < bins; ++k) {
            const double projection = (probe_[k] - power_[k] - d * d) / (2 * d);
            if (!j) {
                real[k] = float(projection);
            } else {
                imag[k] = (k == 0 || k == 256) ? 0.f :
                    float((real[k] * cosine_[k] - projection) / sine_[k]);
            }
        }
    }
}

void AudioFrontend::Enhance(float* block) {
    std::move(history_ + hop, history_ + size, history_);
    std::copy_n(block, hop, history_ + size - hop);
    for (int i = 0; i < size; ++i) frame_[i] = history_[i] * window_[i];
    Transform(frame_, real_, imag_);
    for (int k = 0; k < bins; ++k) {
        const float power = real_[k] * real_[k] + imag_[k] * imag_[k];
        const float mask = std::max(.2f, 1 - tail_[k] / (power + 1e-8f));
        tail_[k] += (1 - .9f) * (power - tail_[k]);
        real_[k] *= mask;
        imag_[k] *= mask;
        if (k > 0 && k < 256) {
            real_[size - k] = real_[k];
            imag_[size - k] = -imag_[k];
        }
    }

    // Real inverse DFT = (Re FFT(real) + Im FFT(imag)) / N.
    Transform(real_, even_, frame_);
    Transform(imag_, frame_, odd_);
    for (int i = 0; i < size; ++i) {
        const int k = i <= 256 ? i : size - i;
        const float sample = even_[k] + (i <= 256 ? odd_[k] : -odd_[k]);
        ola_[i] += sample / size * window_[i];
    }
    for (int i = 0; i < hop; ++i)
        block[i] = std::clamp(ola_[i] / norm_[i], -1.f, 1.f);
    // Suppress spectral leakage into the initial 352 samples of zero padding.
    const int emitted = int(std::min<uint64_t>(highpass_.TotalFrames() - 1, 3)) * hop;
    if (emitted < size - hop)
        std::fill_n(block, std::min(hop, size - hop - emitted), 0.f);
    std::move(ola_ + hop, ola_ + size, ola_);
    std::fill_n(ola_ + size - hop, hop, 0.f);
}
} // namespace edge
