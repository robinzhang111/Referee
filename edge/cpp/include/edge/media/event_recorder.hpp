#pragma once
#include "edge/media/monotonic_aligner.hpp"
#include <atomic>
#include <condition_variable>
#include <filesystem>
#include <thread>

namespace edge::media {
struct ClipRequest {
    std::string event_id;
    TriggerEvent trigger;
    double pre_sec = 5., post_sec = 5.;
};
struct ClipResult {
    std::string event_id, mp4_path, meta_json_path;
    double remux_elapsed_ms = 0, idr_aligned_pre_sec = 0, av_skew_ms = 0;
    bool ok = false;
    std::string error;
};

class IMp4Remuxer {
public:
    virtual ~IMp4Remuxer() = default;
    virtual bool Remux(const AlignedClipSnapshot&, const std::string&, double*, std::string*) = 0;
    virtual const char* BackendName() const = 0;
};

class FfmpegCliRemuxer final : public IMp4Remuxer {
public:
    explicit FfmpegCliRemuxer(std::string executable = "ffmpeg") : executable_(std::move(executable)) {}
    bool Remux(const AlignedClipSnapshot&, const std::string&, double*, std::string*) override;
    const char* BackendName() const override { return "ffmpeg_cli"; }
private:
    std::string executable_;
};

#ifdef EDGE_ENABLE_AVFORMAT
class AvFormatRemuxer final : public IMp4Remuxer {
public:
    bool Remux(const AlignedClipSnapshot&, const std::string&, double*, std::string*) override;
    const char* BackendName() const override { return "libavformat"; }
};
#endif

class AsyncEventRecorder {
public:
    AsyncEventRecorder(std::filesystem::path dir, std::unique_ptr<IMp4Remuxer> backend,
                       size_t max_queue_size = 16);
    ~AsyncEventRecorder() { Stop(); }
    bool Enqueue(ClipRequest req, AlignedClipSnapshot snapshot);
    void Stop(bool drain = true);
    size_t DroppedEvents() const { return dropped_; }
    size_t CompletedEvents() const { return completed_; }
    size_t FailedEvents() const { return failed_; }
    double MeanRemuxMs() const;
    double P95RemuxMs() const;
private:
    void Run();
    void Write(const ClipRequest&, const AlignedClipSnapshot&);
    std::filesystem::path dir_;
    std::unique_ptr<IMp4Remuxer> backend_;
    size_t capacity_;
    std::deque<std::pair<ClipRequest, AlignedClipSnapshot>> queue_;
    std::mutex mutex_;
    std::condition_variable ready_;
    bool stopped_ = false;
    std::atomic<size_t> dropped_{0}, completed_{0}, failed_{0};
    mutable std::mutex stats_;
    std::vector<double> times_;
    std::thread worker_;
};
}
