#pragma once
#include <cstdint>
#include <string>
#include <vector>
#ifdef EDGE_ENABLE_MPP
#include <rk_mpi.h>
#endif

namespace edge::media {
enum class MediaTrack { kVideoH264, kAudioPcm16 };
struct EncodedPacket {
    MediaTrack track = MediaTrack::kVideoH264;
    std::vector<uint8_t> data;
    int64_t monotonic_ns = 0, pts_us = 0, dts_us = 0;
    bool is_keyframe = false;
};

class IVideoSource {
public:
    virtual ~IVideoSource() = default;
    virtual bool Open() = 0;
    virtual bool ReadPacket(EncodedPacket& out) = 0;
    virtual int Fps() const = 0;
    virtual int Width() const = 0;
    virtual int Height() const = 0;
    virtual void Close() = 0;
};

class MockH264VideoSource final : public IVideoSource {
public:
    explicit MockH264VideoSource(int fps = 30, int gop_size = 30, size_t target_bytes = 0,
                                 std::string path = {}, int64_t start_ns = 0,
                                 int width = 160, int height = 96);
    bool Open() override;
    bool ReadPacket(EncodedPacket& out) override;
    int Fps() const override { return fps_; }
    int Width() const override { return width_; }
    int Height() const override { return height_; }
    void Close() override;
private:
    int fps_, gop_, width_, height_;
    size_t target_;
    std::string path_;
    int64_t start_, index_ = 0;
    std::vector<EncodedPacket> frames_;
};


#ifdef EDGE_ENABLE_MPP
class MppVideoSource final : public IVideoSource {
public:
    // Borrow a live DMA frame for one submission. PTS is monotonic microseconds.
    using NextFrame = MppFrame (*)();
    MppVideoSource(NextFrame next, int fps, int width, int height)
        : next_(next), fps_(fps), width_(width), height_(height) {}
    ~MppVideoSource() override { Close(); }
    bool Open() override;
    bool ReadPacket(EncodedPacket& out) override;
    int Fps() const override { return fps_; }
    int Width() const override { return width_; }
    int Height() const override { return height_; }
    void Close() override;
private:
    NextFrame next_;
    MppCtx ctx_ = nullptr;
    MppApi* api_ = nullptr;
    int fps_, width_, height_;
    MppVideoSource(const MppVideoSource&) = delete;
    MppVideoSource& operator=(const MppVideoSource&) = delete;
};

#endif
}
