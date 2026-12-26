#pragma once
#include "edge/media/gop_ring_buffer.hpp"
#include "edge/trigger_fsm.hpp"

namespace edge::media {
class AudioPacketRingBuffer {
public:
    explicit AudioPacketRingBuffer(double retention_sec = 10.) : retention_(retention_sec) {}
    void Push(EncodedPacket pkt);
    bool ExtractWindow(int64_t start, int64_t end, std::vector<EncodedPacket>& out) const;
private:
    double retention_;
    mutable std::mutex mutex_;
    std::deque<std::shared_ptr<const EncodedPacket>> packets_;
};

struct AlignedClipSnapshot {
    std::vector<EncodedPacket> video, audio;
    double idr_aligned_pre_sec = 0, av_skew_ms = 0;
    int64_t clip_end_monotonic_ns = 0;
    int fps = 30, width = 160, height = 96;
};

class MonotonicEventAligner {
public:
    MonotonicEventAligner(const GopRingBuffer& video, const AudioPacketRingBuffer& audio)
        : video_(video), audio_(audio) {}
    bool AlignForTrigger(const TriggerEvent& trigger, double pre_sec, double post_sec,
                         AlignedClipSnapshot& out) const;
private:
    const GopRingBuffer& video_;
    const AudioPacketRingBuffer& audio_;
};

}
