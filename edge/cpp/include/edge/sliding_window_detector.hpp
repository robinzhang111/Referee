#pragma once
#include "edge/frontend_gate.hpp"
#include "edge/inference_engine.hpp"
#include "edge/streaming_mel.hpp"
#include "edge/trigger_fsm.hpp"

namespace edge {
struct SlidingDetectorConfig {
    double hop_sec = .5;
    FrontendGateConfig gate{};
    TriggerFsmConfig fsm{};
};

class SlidingWindowDetector {
public:
    SlidingWindowDetector(IInferenceEngine& engine, SlidingDetectorConfig config = {});
    // One continuous stream. Caller reserves event capacity before capture.
    void PushAudio(const float* pcm, size_t n, int64_t chunk_start_monotonic_ns,
                   std::vector<TriggerEvent>& events);
    void Flush(std::vector<TriggerEvent>& events);
    size_t InferCount() const { return inferred_; }
    double GateSkipRatio() const { return hops_ ? double(hops_ - inferred_) / hops_ : 0; }
    double LastInferMs() const { return last_ms_; }
    double TotalInferMs() const { return total_ms_; }

private:
    void Consume(size_t n, std::vector<TriggerEvent>& events);
    void Append(const float* frame, std::vector<TriggerEvent>& events, bool final = false);
    void Score(std::vector<TriggerEvent>& events, bool final);
    IInferenceEngine& engine_;
    FrontendGate gate_;
    StreamingMelExtractor mel_;
    HysteresisTriggerFsm fsm_;
    TriggerFsmConfig thresholds_;
    std::vector<float> ring_, input_;
    float pcm_[160], logits_[kLogitsSize];
    size_t hop_, buffered_ = 0, frames_ = 0, scored_ = 0, hops_ = 0, inferred_ = 0;
    int64_t base_ = 0;
    double last_ms_ = 0, total_ms_ = 0;
    bool awake_ = false, active_ = false, started_ = false, previous_pass_ = false;
};
} // namespace edge
