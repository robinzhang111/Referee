#pragma once
#include "edge/media/event_recorder.hpp"
#include <filesystem>
#include <fstream>

namespace edge::media {
class Mp4ReplayFeeder {
public:
    Mp4ReplayFeeder(const std::filesystem::path& source, const std::filesystem::path& temp_root,
                    std::string ffmpeg = "ffmpeg", bool realtime_pacing = false);
    ~Mp4ReplayFeeder();
    bool Read(EncodedPacket& packet);
    int64_t StartNs() const { return start_ns_; }
    int64_t PositionNs() const { return position_ns_; }
    double Fps() const { return fps_; }
    int Width() const { return width_; }
    int Height() const { return height_; }
    double MaxGopSec() const { return max_gop_; }
    const std::string& Codec() const { return codec_; }
private:
    void NextVideo();
    std::filesystem::path scratch_;
    std::ifstream index_, video_, audio_;
    EncodedPacket next_;
    std::string codec_;
    int width_, height_;
    double fps_, tick_us_ = 0, max_gop_ = 0;
    int64_t start_ns_ = 0, position_ns_ = 0, samples_ = 0, last_key_us_ = 0;
    size_t bytes_ = 0;
    bool realtime_;
};

// Use the original container's sample tables to retain B-frame timestamps.
std::unique_ptr<IMp4Remuxer> MakeReplayRemuxer(std::string ffmpeg, std::string source);
} // namespace edge::media
