#pragma once
#include <cstdint>
#include <vector>

namespace edge {
struct TriggerFsmConfig {
    float onset_threshold = .50f, offset_threshold = .25f;
    double min_duration_sec = .12, max_duration_sec = 3., merge_gap_sec = .35, frame_step_sec = .04;
};
struct TriggerEvent {
    int64_t trigger_monotonic_ns;
    double onset_sec, end_sec;
    float peak_prob;
};
class HysteresisTriggerFsm {
public:
    explicit HysteresisTriggerFsm(TriggerFsmConfig config = {}) : config_(config) {}
    // Reserve space for the maximum number of events in the caller's window.
    void Update(double time, int64_t ns, float prob, std::vector<TriggerEvent>& events);
    void Flush(std::vector<TriggerEvent>& events);
private:
    TriggerFsmConfig config_;
    TriggerEvent candidate_{};
    bool active_ = false, pending_ = false;
};
} // namespace edge
