#include "edge/trigger_fsm.hpp"

namespace edge {
void HysteresisTriggerFsm::Update(double time, int64_t ns, float prob,
                                  std::vector<TriggerEvent>& events) {
    if (active_ && prob < config_.offset_threshold) active_ = false;
    if (!active_ && pending_ && time - candidate_.end_sec > config_.merge_gap_sec + 1e-12)
        Flush(events);
    if (!active_ && prob < config_.onset_threshold) return;
    if (!pending_) {
        candidate_ = {ns, time, time, prob};
        pending_ = true;
    }
    active_ = true;
    candidate_.end_sec = time + config_.frame_step_sec;
    if (prob > candidate_.peak_prob) {
        candidate_.peak_prob = prob;
        candidate_.trigger_monotonic_ns = ns;
    }
}

void HysteresisTriggerFsm::Flush(std::vector<TriggerEvent>& events) {
    if (!pending_) return;
    const double duration = candidate_.end_sec - candidate_.onset_sec;
    if (duration >= config_.min_duration_sec - 1e-12 && duration <= config_.max_duration_sec + 1e-12)
        events.push_back(candidate_);
    active_ = pending_ = false;
}
} // namespace edge
