#include "edge/media/monotonic_aligner.hpp"
#include <cmath>

namespace edge::media {
void AudioPacketRingBuffer::Push(EncodedPacket pkt) {
    if (pkt.track != MediaTrack::kAudioPcm16 || pkt.data.empty() || pkt.data.size() % 2) return;
    auto packet = std::make_shared<const EncodedPacket>(std::move(pkt));
    std::lock_guard lock(mutex_);
    if (!packets_.empty() && packet->monotonic_ns < packets_.back()->monotonic_ns) return;
    packets_.push_back(packet);
    while (!packets_.empty() && packet->monotonic_ns - packets_.front()->monotonic_ns > retention_ * 1e9)
        packets_.pop_front();
}

bool AudioPacketRingBuffer::ExtractWindow(int64_t start, int64_t end, std::vector<EncodedPacket>& out) const {
    out.clear();
    std::vector<std::shared_ptr<const EncodedPacket>> refs;
    {
        std::lock_guard lock(mutex_);
        for (auto& pkt : packets_) {
            if (pkt->monotonic_ns > end) break;
            if (pkt->monotonic_ns >= start) refs.push_back(pkt);
        }
    }
    out.reserve(refs.size());
    for (auto& ref : refs) out.push_back(*ref);
    return !out.empty();
}

bool MonotonicEventAligner::AlignForTrigger(const TriggerEvent& trigger, double pre, double post,
                                            AlignedClipSnapshot& out) const {
    out = {};
    if (!(pre >= 0 && post >= 0)) return false;
    const auto t = trigger.trigger_monotonic_ns;
    const auto end = t + std::llround(post * 1e9);
    if (!video_.ExtractWindow(t - std::llround(pre * 1e9), end, out.video)) return false;
    auto start = out.video.front().monotonic_ns;
    if (start > t || !audio_.ExtractWindow(start, end, out.audio)) return false;
    out.clip_end_monotonic_ns = end;
    out.idr_aligned_pre_sec = (t - start) / 1e9;
    out.av_skew_ms = (out.audio.front().monotonic_ns - start) / 1e6;
    return true;
}
}
