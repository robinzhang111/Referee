#include "edge/sliding_window_detector.hpp"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <stdexcept>

namespace edge {
SlidingWindowDetector::SlidingWindowDetector(IInferenceEngine& engine, SlidingDetectorConfig config)
    : engine_(engine), gate_(config.gate), fsm_(config.fsm), thresholds_(config.fsm),
      ring_(kMelSize, float((std::log(1e-7) + 4.5) / 5)), input_(kMelSize) {
    if (!(config.hop_sec >= .2 && config.hop_sec <= 2 && config.gate.sample_rate == 16000 &&
          thresholds_.frame_step_sec == .04 && thresholds_.offset_threshold > 0 &&
          thresholds_.offset_threshold <= thresholds_.onset_threshold && thresholds_.onset_threshold <= 1))
        throw std::invalid_argument("invalid sliding detector configuration");
    hop_ = std::lround(config.hop_sec * 100);
}

void SlidingWindowDetector::PushAudio(const float* pcm, size_t n, int64_t ns,
                                      std::vector<TriggerEvent>& events) {
    if (!n) return;
    if (!pcm) throw std::invalid_argument("missing PCM");
    if (!started_) {
        base_ = ns;
        started_ = true;
    }
    while (n) {
        const auto count = std::min(n, 160 - buffered_);
        std::copy_n(pcm, count, pcm_ + buffered_);
        buffered_ += count;
        pcm += count;
        n -= count;
        if (buffered_ == 160) Consume(buffered_, events);
    }
}

void SlidingWindowDetector::Consume(size_t n, std::vector<TriggerEvent>& events) {
    float filtered[160], frame[128];
    // Mel needs 257 samples of lookahead. Pair the emitted center with its gate frame.
    const bool pass = gate_.ProcessFrame(pcm_, n, filtered);
    awake_ |= previous_pass_;
    if (mel_.PushSamples(pcm_, n, frame, 1)) Append(frame, events);
    previous_pass_ = pass;
    buffered_ = 0;
}

void SlidingWindowDetector::Append(const float* frame, std::vector<TriggerEvent>& events, bool final) {
    for (size_t band = 0; band < 128; ++band)
        ring_[band * 1000 + frames_ % 1000] = frame[band];
    if (++frames_ % hop_ == 0 || final) Score(events, final);
}

void SlidingWindowDetector::Score(std::vector<TriggerEvent>& events, bool final) {
    using Clock = std::chrono::steady_clock;
    // Keep the half-bin remainder across 50-frame hops (12, 13, 12, 13 ...).
    const size_t end = (frames_ + (final ? 3 : 0)) / 4;
    if (end == scored_) return;
    ++hops_;
    const bool infer = awake_ || active_;
    if (infer) {
        const auto head = frames_ % 1000;
        for (size_t band = 0; band < 128; ++band) {
            auto src = ring_.data() + band * 1000;
            auto dst = input_.data() + band * 1000;
            std::copy_n(src + head, 1000 - head, dst);
            std::copy_n(src, head, dst + 1000 - head);
        }
        const auto start = Clock::now();
        if (!engine_.Infer(input_.data(), input_.size(), logits_, kLogitsSize))
            throw std::runtime_error("sliding inference failed");
        last_ms_ = std::chrono::duration<double, std::milli>(Clock::now() - start).count();
        total_ms_ += last_ms_;
        ++inferred_;
    }
    for (; scored_ < end; ++scored_) {
        const auto i = kLogitsSize - (end - scored_);
        const float prob = infer ? 1.f / (1.f + std::exp(-logits_[i])) : 0.f;
        active_ = prob >= (active_ ? thresholds_.offset_threshold : thresholds_.onset_threshold);
        fsm_.Update(scored_ * .04, base_ + scored_ * 40000000LL, prob, events);
    }
    awake_ = false;
}

void SlidingWindowDetector::Flush(std::vector<TriggerEvent>& events) {
    if (buffered_) Consume(buffered_, events);
    float tail[256];
    auto count = mel_.Flush(tail, 2);
    awake_ |= previous_pass_;
    for (size_t i = 0; i < count; ++i) Append(tail + i * 128, events, i + 1 == count);
    fsm_.Flush(events);
}
} // namespace edge
