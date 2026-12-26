#include "edge/media/video_source.hpp"
#include <fstream>
#include <iterator>

namespace edge::media {
namespace {
// Baseline CAVLC: uniform grey I16x16 macroblocks followed by skipped P slices.
struct Bits {
    std::vector<uint8_t> bytes;
    unsigned count = 0;
    void put(unsigned value, int n = 1) {
        while (n--) {
            if (!(count % 8)) bytes.push_back(0);
            bytes.back() |= ((value >> n) & 1) << (7 - count++ % 8);
        }
    }
    void ue(unsigned value) {
        int zeros = 0;
        for (auto v = value + 1; v > 1; v >>= 1) ++zeros;
        put(0, zeros);
        put(value + 1, zeros + 1);
    }
    void append(std::vector<uint8_t>& dst, uint8_t header) {
        put(1);
        dst.insert(dst.end(), {0, 0, 0, 1, header});
        int zeros = 0;
        for (auto byte : bytes) {
            if (zeros == 2 && byte <= 3) {
                dst.push_back(3);
                zeros = 0;
            }
            dst.push_back(byte);
            zeros = byte ? 0 : zeros + 1;
        }
    }
};

EncodedPacket frame(int i, int fps, int w, int h) {
    EncodedPacket packet;
    auto& data = packet.data;
    packet.is_keyframe = i == 0;
    if (!i) {
        Bits s;
        s.put(66, 8);
        s.put(0xc0, 8);
        s.put(40, 8);
        s.ue(0);
        s.ue(12); // 16-bit frame_num
        s.ue(2); // inferred POC
        s.ue(1);
        s.put(0);
        s.ue(w / 16 - 1);
        s.ue(h / 16 - 1);
        s.put(0b1101, 4); // progressive, direct8x8, no crop, VUI
        s.put(1, 5); // timing_info_present
        s.put(1, 32);
        s.put(fps * 2, 32);
        s.put(0b10000, 5);
        s.append(data, 0x67);
        Bits p;
        p.ue(0);
        p.ue(0);
        p.put(0, 2);
        p.ue(0);
        p.ue(0);
        p.ue(0);
        p.put(0, 3);
        p.ue(0);
        p.ue(0);
        p.ue(0);
        p.put(0, 3);
        p.append(data, 0x68);
    }
    Bits slice;
    slice.ue(0);
    slice.ue(i ? 0 : 2);
    slice.ue(0);
    slice.put(i, 16);
    if (!i) slice.ue(0);
    slice.put(0, i ? 3 : 2);
    slice.ue(0); // slice_qp_delta
    int blocks = (w / 16) * (h / 16);
    if (i) slice.ue(blocks);
    else for (int j = 0; j < blocks; ++j) {
        slice.ue(3);
        slice.ue(0);
        slice.ue(0);
        slice.put(1);
    }
    slice.append(data, i ? 0x41 : 0x65);
    return packet;
}

size_t nextNal(const std::vector<uint8_t>& data, size_t pos) {
    for (; pos + 3 < data.size(); ++pos)
        if (!data[pos] && !data[pos+1] && (data[pos+2] == 1 ||
            (!data[pos+2] && data[pos+3] == 1))) return pos;
    return data.size();
}
}

MockH264VideoSource::MockH264VideoSource(int fps, int gop, size_t target, std::string path,
                                         int64_t start, int width, int height)
    : fps_(fps), gop_(gop), width_(width), height_(height), target_(target),
      path_(std::move(path)), start_(start) {}

bool MockH264VideoSource::Open() {
    Close();
    if (fps_ <= 0 || gop_ <= 0 || gop_ > 65536 || width_ <= 0 || height_ <= 0) return false;
    if (path_.empty()) {
        if (width_ % 16 || height_ % 16) return false;
        for (int i = 0; i < gop_; ++i)
            frames_.push_back(frame(i, fps_, width_, height_));
        return true;
    }
    std::ifstream file(path_, std::ios::binary);
    std::vector<uint8_t> raw(std::istreambuf_iterator<char>(file), {});
    EncodedPacket packet;
    bool vcl = false;
    for (size_t pos = nextNal(raw, 0); pos < raw.size();) {
        auto header = pos + (raw[pos+2] ? 3 : 4);
        auto end = nextNal(raw, header);
        if (header >= end) return false;
        int type = raw[header] & 31;
        bool slice = type == 1 || type == 5;
        if (slice && header + 1 >= end) return false;
        // first_mb_in_slice == 0 begins a new access unit.
        if (vcl && ((slice && (raw[header+1] & 128)) || (type >= 6 && type <= 9))) {
            frames_.push_back(std::move(packet));
            packet = {};
            vcl = false;
        }
        packet.data.insert(packet.data.end(), raw.begin()+pos, raw.begin()+end);
        packet.is_keyframe |= type == 5;
        vcl |= slice;
        pos = end;
    }
    if (vcl) frames_.push_back(std::move(packet));
    return !frames_.empty();
}

bool MockH264VideoSource::ReadPacket(EncodedPacket& out) {
    if (frames_.empty() || (!path_.empty() && size_t(index_) >= frames_.size())) return false;
    out = frames_[index_ % frames_.size()];
    if (path_.empty() && target_ >= out.data.size() + 6) {
        out.data.insert(out.data.end(), {0, 0, 0, 1, 12});
        out.data.resize(target_ - 1, 0xff);
        out.data.push_back(0x80);
    }
    out.pts_us = out.dts_us = index_ * 1000000 / fps_;
    out.monotonic_ns = start_ + index_++ * 1000000000LL / fps_;
    return true;
}

void MockH264VideoSource::Close() {
    frames_.clear();
    index_ = 0;
}
}
