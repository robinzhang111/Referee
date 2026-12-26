#include "edge/media/gop_ring_buffer.hpp"

namespace edge::media {
void GopRingBuffer::Push(EncodedPacket pkt) {
    if (pkt.track != MediaTrack::kVideoH264 || pkt.data.empty()) return;
    auto packet = std::make_shared<const EncodedPacket>(std::move(pkt));
    std::lock_guard lock(mutex_);
    if (packets_.empty() && !packet->is_keyframe) return;
    if (!packets_.empty() && packet->monotonic_ns < packets_.back()->monotonic_ns) return;
    packets_.push_back(packet);
    bytes_ += packet->data.size();
    gops_ += packet->is_keyframe;
    // An oversized active GOP cannot be truncated. Drop it and wait for the next IDR.
    while (!packets_.empty() && (bytes_ > config_.max_bytes ||
           packet->monotonic_ns - packets_.front()->monotonic_ns > config_.retention_sec * 1e9)) {
        do {
            bytes_ -= packets_.front()->data.size();
            packets_.pop_front();
        } while (!packets_.empty() && !packets_.front()->is_keyframe);
        --gops_;
        ++dropped_;
    }
}

bool GopRingBuffer::ExtractWindow(int64_t start, int64_t end, std::vector<EncodedPacket>& out) const {
    out.clear();
    if (start > end) return false;
    std::vector<std::shared_ptr<const EncodedPacket>> refs;
    {
        std::lock_guard lock(mutex_);
        auto first = packets_.begin();
        for (auto it = first; it != packets_.end() && (*it)->monotonic_ns <= start; ++it)
            if ((*it)->is_keyframe) first = it;
        auto last = first;
        while (last != packets_.end() && (*last)->monotonic_ns <= end) ++last;
        refs.assign(first, last);
    }
    out.reserve(refs.size());
    for (auto& ref : refs) out.push_back(*ref);
    return !out.empty();
}

size_t GopRingBuffer::CurrentBytes() const {
    std::lock_guard lock(mutex_);
    return bytes_;
}
size_t GopRingBuffer::PacketCount() const {
    std::lock_guard lock(mutex_);
    return packets_.size();
}
size_t GopRingBuffer::GopCount() const {
    std::lock_guard lock(mutex_);
    return gops_;
}
size_t GopRingBuffer::DroppedGops() const {
    std::lock_guard lock(mutex_);
    return dropped_;
}
double GopRingBuffer::SpanSec() const {
    std::lock_guard lock(mutex_);
    return packets_.empty() ? 0 : (packets_.back()->monotonic_ns - packets_.front()->monotonic_ns) / 1e9;
}
}
