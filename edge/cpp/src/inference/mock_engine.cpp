#include "edge/inference_engine.hpp"
#include <algorithm>

namespace edge {
bool MockInferenceEngine::Init(const EngineConfig& config) {
    if (!config.mock_logits.empty() && config.mock_logits.size() != kLogitsSize) return false;
    curve_ = config.mock_logits;
    return true;
}

bool MockInferenceEngine::Infer(const float* mel, size_t size, float* logits, size_t count) {
    if (!mel || !logits || size != kMelSize || count != kLogitsSize) return false;
    if (!curve_.empty()) {
        std::copy(curve_.begin(), curve_.end(), logits);
        return true;
    }
    for (size_t t = 0; t < count; ++t) {
        float peak = -3;
        for (size_t band = 80; band < 128; ++band)
            for (size_t i = 0; i < 4; ++i)
                peak = std::max(peak, mel[band * 1000 + t * 4 + i]);
        logits[t] = 5 * (peak - 1);
    }
    return true;
}
} // namespace edge
