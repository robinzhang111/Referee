#pragma once
#include "edge/media/video_source.hpp"
#include <deque>
#include <memory>
#include <mutex>

namespace edge::media {
struct GopRingConfig {
    double retention_sec = 10.;
    size_t max_bytes = 12 * 1024 * 1024;
};

class GopRingBuffer {
public:
    explicit GopRingBuffer(GopRingConfig config = {}) : config_(config) {}
    void Push(EncodedPacket pkt);
    bool ExtractWindow(int64_t start, int64_t end, std::vector<EncodedPacket>& out) const;
    size_t CurrentBytes() const;
    size_t PacketCount() const;
    size_t GopCount() const;
    size_t DroppedGops() const;
    double SpanSec() const;
private:
    GopRingConfig config_;
    mutable std::mutex mutex_;
    std::deque<std::shared_ptr<const EncodedPacket>> packets_;
    size_t bytes_ = 0, gops_ = 0, dropped_ = 0;
};

}
