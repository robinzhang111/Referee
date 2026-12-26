#include "edge/media/event_recorder.hpp"
#include <algorithm>
#include <cmath>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <numeric>

namespace edge::media {
namespace fs = std::filesystem;
AsyncEventRecorder::AsyncEventRecorder(fs::path dir, std::unique_ptr<IMp4Remuxer> backend,
                                       size_t capacity)
    : dir_(std::move(dir)), backend_(std::move(backend)), capacity_(capacity) {
    if (!backend_) throw std::invalid_argument("missing remuxer");
    fs::create_directories(dir_);
    worker_ = std::thread(&AsyncEventRecorder::Run, this);
}

bool AsyncEventRecorder::Enqueue(ClipRequest req, AlignedClipSnapshot snapshot) {
    std::unique_lock lock(mutex_, std::try_to_lock);
    if (!lock || stopped_ || queue_.size() >= capacity_) {
        ++dropped_;
        return false;
    }
    queue_.emplace_back(std::move(req), std::move(snapshot));
    lock.unlock();
    ready_.notify_one();
    return true;
}

void AsyncEventRecorder::Stop(bool drain) {
    {
        std::lock_guard lock(mutex_);
        stopped_ = true;
        if (!drain) {
            dropped_ += queue_.size();
            queue_.clear();
        }
    }
    ready_.notify_one();
    if (worker_.joinable()) worker_.join();
}

void AsyncEventRecorder::Run() {
    for (;;) {
        std::unique_lock lock(mutex_);
        ready_.wait(lock, [&] { return stopped_ || !queue_.empty(); });
        if (queue_.empty()) return;
        auto job = std::move(queue_.front());
        queue_.pop_front();
        lock.unlock();
        try {
            Write(job.first, job.second);
            ++completed_;
        } catch (const std::exception& e) {
            ++failed_;
            std::cerr << "event write failed: " << e.what() << '\n';
        }
    }
}

void AsyncEventRecorder::Write(const ClipRequest& req, const AlignedClipSnapshot& clip) {
    const auto& id = req.event_id;
    const auto& t = req.trigger;
    if (id.empty() || id.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-") !=
            std::string::npos || clip.video.empty() || !clip.video.front().is_keyframe ||
        clip.audio.empty() || !std::isfinite(t.onset_sec) || !std::isfinite(t.end_sec) ||
        !std::isfinite(t.peak_prob)) throw std::invalid_argument("bad event");
    auto mp4 = dir_ / (id + ".mp4");
    auto meta = dir_ / (id + ".json");
    auto tmp = dir_ / (id + ".json.tmp");
    auto staging = dir_ / (id + ".tmp.mp4");
    if (fs::exists(meta) || fs::exists(mp4)) throw std::runtime_error("duplicate event " + id);
    double elapsed = 0;
    std::string error;
    bool published = false;
    try {
        if (!backend_->Remux(clip, staging.u8string(), &elapsed, &error) || !fs::file_size(staging))
            throw std::runtime_error(error.empty() ? "empty remux" : error);
        std::ofstream json;
        json.exceptions(std::ios::failbit | std::ios::badbit);
        json.open(tmp);
        json << std::setprecision(12)
             << R"({"schema_version":"1.0","event_id":)" << std::quoted(id)
             << R"(,"trigger_monotonic_ns":)" << t.trigger_monotonic_ns
             << R"(,"onset_sec":)" << t.onset_sec
             << R"(,"end_sec":)" << t.end_sec
             << R"(,"peak_prob":)" << t.peak_prob
             << R"(,"clip_start_monotonic_ns":)" << clip.video.front().monotonic_ns
             << R"(,"clip_end_monotonic_ns":)" << clip.clip_end_monotonic_ns
             << R"(,"idr_aligned_pre_sec":)" << clip.idr_aligned_pre_sec
             << R"(,"av_skew_ms":)" << clip.av_skew_ms
             << R"(,"remux_elapsed_ms":)" << elapsed
             << R"(,"mp4_file":)" << std::quoted(mp4.filename().string())
             << R"(,"video_packets":)" << clip.video.size()
             << R"(,"audio_packets":)" << clip.audio.size()
             << R"(,"remux_backend":)" << std::quoted(backend_->BackendName()) << "}\n";
        json.close();
        fs::rename(staging, mp4);
        published = true;
        fs::rename(tmp, meta);
    } catch (...) {
        std::error_code ec;
        fs::remove(tmp, ec);
        fs::remove(staging, ec);
        if (published) fs::remove(mp4, ec);
        throw;
    }
    std::lock_guard lock(stats_);
    times_.push_back(elapsed);
}

double AsyncEventRecorder::MeanRemuxMs() const {
    std::lock_guard lock(stats_);
    return times_.empty() ? 0 : std::accumulate(times_.begin(), times_.end(), 0.) / times_.size();
}

double AsyncEventRecorder::P95RemuxMs() const {
    std::lock_guard lock(stats_);
    if (times_.empty()) return 0;
    auto copy = times_;
    auto pos = copy.begin() + size_t(std::ceil(.95 * copy.size())) - 1;
    std::nth_element(copy.begin(), pos, copy.end());
    return *pos;
}
}
