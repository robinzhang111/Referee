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

AudioFrontend::AudioFrontend(Mode mode) : mode_(mode), highpass_({false, 16000, 250.f}) {
    const double step = 2 * std::acos(-1.) / size;
    for (int i = 0; i < size; ++i) {
        window_[i] = float(.5 - .5 * std::cos(step * i));
        norm_[i % hop] += window_[i] * window_[i];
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
    const float desired = std::min(4.f, .1f / std::max(1e-8f, std::sqrt(power / hop)));
    const float alpha = desired < gain_ ? .60653066f : .95122945f;
    gain_ += (1 - alpha) * (desired - gain_);
    for (int i = 0; i < hop; ++i)
        output[i] = std::clamp(output[i] * gain_, -1.f, 1.f);
    if (mode_ == Mode::AgcDereverb) Enhance(output);
}

void AudioFrontend::Enhance(float* block) {
    std::move(history_ + hop, history_ + size, history_);
    std::copy_n(block, hop, history_ + size - hop);
    for (int i = 0; i < size; ++i) frame_[i] = history_[i] * window_[i];
    fft.ForwardReal(frame_, real_, imag_);
    constexpr float decay = .88f;
    float weight = 1 - decay;
    for (int i = 0; i < delay; ++i) weight *= decay;
    auto& delayed = delay_ring_[(highpass_.TotalFrames() - 1) % delay];
    for (int k = 0; k < bins; ++k) {
        const float power = real_[k] * real_[k] + imag_[k] * imag_[k];
        tail_[k] = decay * tail_[k] + weight * delayed[k];
        delayed[k] = power;
        const float mask = std::max(.35f, 1 - .03f * tail_[k] / (power + 1e-8f));
        real_[k] *= mask;
        imag_[k] *= mask;
    }
    fft.InverseReal(real_, imag_, frame_);
    for (int i = 0; i < size; ++i) ola_[i] += frame_[i] * window_[i];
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
