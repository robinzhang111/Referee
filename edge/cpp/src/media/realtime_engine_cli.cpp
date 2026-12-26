#include "edge/media/mp4_replay_feeder.hpp"
#include "edge/sliding_window_detector.hpp"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <iostream>
#include <numeric>
#include <stdexcept>
#include <sstream>
#ifdef _WIN32
#include <windows.h>
#include <psapi.h>
#else
#include <sys/resource.h>
#endif

using namespace edge;
using namespace edge::media;
namespace fs = std::filesystem;
using Clock = std::chrono::steady_clock;

namespace {
size_t PeakKb() {
#ifdef _WIN32
    PROCESS_MEMORY_COUNTERS stats{};
    if (!GetProcessMemoryInfo(GetCurrentProcess(), &stats, sizeof(stats)))
        throw std::runtime_error("RSS query failed");
    return stats.PeakWorkingSetSize / 1024;
#else
    rusage stats{};
    getrusage(RUSAGE_SELF, &stats);
    return stats.ru_maxrss;
#endif
}

struct Options {
    std::string mp4, model, backend = "onnx", ffmpeg = "ffmpeg", dir = "events";
    SlidingDetectorConfig config;
    double pre = 5, post = 5;
    bool realtime = false;
};
}

#ifdef _WIN32
int wmain(int argc, wchar_t** argv) try {
#else
int main(int argc, char** argv) try {
#endif
    Options opts;
    for (int i = 1; i < argc; ++i) {
        auto key = fs::path(argv[i]).u8string();
        if (key == "--realtime") {
            opts.realtime = true;
            continue;
        }
        if (++i == argc) throw std::invalid_argument("missing value for " + key);
        auto value = fs::path(argv[i]).u8string();
        if (key == "--mp4") opts.mp4 = value;
        else if (key == "--model") opts.model = value;
        else if (key == "--backend") opts.backend = value;
        else if (key == "--out-dir") opts.dir = value;
        else if (key == "--ffmpeg-path") opts.ffmpeg = value;
        else if (key == "--gate") {
            if (value != "on" && value != "off") throw std::invalid_argument("expected on or off");
            opts.config.gate.enabled = value == "on";
        } else {
            size_t pos;
            double n = std::stod(value, &pos);
            if (pos != value.size() || !std::isfinite(n) || n < 0 || n > 86400)
                throw std::invalid_argument("invalid " + key);
            if (key == "--hop-sec") opts.config.hop_sec = n;
            else if (key == "--onset") opts.config.fsm.onset_threshold = float(n);
            else if (key == "--offset") opts.config.fsm.offset_threshold = float(n);
            else if (key == "--pre-sec") opts.pre = n;
            else if (key == "--post-sec") opts.post = n;
            else throw std::invalid_argument("unknown " + key);
        }
    }
    if (opts.mp4.empty()) throw std::invalid_argument("--mp4 is required");
    std::unique_ptr<IInferenceEngine> engine;
    if (opts.backend == "mock") engine = std::make_unique<MockInferenceEngine>();
#ifdef EDGE_ENABLE_ORT
    if (opts.backend == "onnx") engine = std::make_unique<OnnxInferenceEngine>();
#endif
    if (!engine || !engine->Init({opts.model})) throw std::runtime_error("cannot initialize " + opts.backend);
    SlidingWindowDetector detector(*engine, opts.config);
    const auto dir = fs::u8path(opts.dir);
    Mp4ReplayFeeder source(fs::u8path(opts.mp4), fs::temp_directory_path(), opts.ffmpeg, opts.realtime);
    const auto retention = opts.pre + std::max(opts.post, opts.config.fsm.max_duration_sec +
        opts.config.fsm.merge_gap_sec + opts.config.hop_sec) + source.MaxGopSec() + .1;
    GopRingBuffer video({retention, 12 * 1024 * 1024});
    AudioPacketRingBuffer audio(retention);
    MonotonicEventAligner aligner(video, audio);
    AsyncEventRecorder recorder(dir, MakeReplayRemuxer(opts.ffmpeg, opts.mp4));
    std::vector<TriggerEvent> events;
    std::vector<double> latency;
    events.reserve(1024);
    latency.reserve(1024);
    size_t pending = 0, missed = 0;
    const auto start = Clock::now();
    auto dispatch = [&](bool eof) {
        if (pending == events.size()) return;
        auto now = Clock::now();
        auto wall = std::chrono::duration_cast<std::chrono::nanoseconds>(now.time_since_epoch()).count();
        auto media = source.StartNs() + source.PositionNs();
        while (latency.size() < events.size()) {
            const auto& event = events[latency.size()];
            const auto delay = ((opts.realtime ? wall : media) - event.trigger_monotonic_ns) / 1e6;
            latency.push_back(delay);
        }
        while (pending < events.size()) {
            const auto& event = events[pending];
            const auto ns = event.trigger_monotonic_ns;
            if (!eof && media < ns + std::llround(opts.post * 1e9)) break;
            const double post = std::min(opts.post, std::max(0., (media - ns) / 1e9));
            AlignedClipSnapshot clip;
            if (aligner.AlignForTrigger(event, opts.pre, post, clip)) {
                clip.width = source.Width();
                clip.height = source.Height();
                clip.fps = int(std::lround(source.Fps()));
                recorder.Enqueue({"event_" + std::to_string(ns), event, opts.pre, post}, std::move(clip));
            } else ++missed;
            ++pending;
        }
    };
    EncodedPacket packet;
    while (source.Read(packet)) {
        if (packet.track == MediaTrack::kVideoH264) {
            video.Push(std::move(packet));
        } else {
            float pcm[160];
            const auto count = packet.data.size() / 2;
            for (size_t i = 0; i < count; ++i)
                pcm[i] = int16_t(packet.data[2*i] | (packet.data[2*i+1] << 8)) / 32768.f;
            auto ns = packet.monotonic_ns;
            audio.Push(std::move(packet));
            detector.PushAudio(pcm, count, ns, events);
            dispatch(false);
        }
    }
    detector.Flush(events);
    dispatch(true);
    recorder.Stop();
    const double elapsed = std::chrono::duration<double>(Clock::now() - start).count();
    for (size_t i = 0; i < events.size(); ++i) {
        const auto& event = events[i];
        std::cout << "peak_sec=" << (event.trigger_monotonic_ns - source.StartNs()) / 1e9
                  << " onset_sec=" << event.onset_sec << " end_sec=" << event.end_sec
                  << " peak_prob=" << event.peak_prob << " trigger_latency_ms=" << latency[i] << '\n';
    }
    std::sort(latency.begin(), latency.end());
    const double mean = latency.empty() ? 0 : std::accumulate(latency.begin(), latency.end(), 0.) / latency.size();
    const double p95 = latency.empty() ? 0 : latency[size_t(std::ceil(latency.size() * .95)) - 1];
    std::ostringstream summary;
    summary << R"({"detected_triggers":)" << events.size()
            << R"(,"completed_clips":)" << recorder.CompletedEvents()
            << R"(,"dropped_clips":)" << missed + recorder.DroppedEvents()
            << R"(,"failed_clips":)" << recorder.FailedEvents()
            << R"(,"trigger_latency_mean_ms":)" << mean
            << R"(,"trigger_latency_p95_ms":)" << p95
            << R"(,"remux_p95_ms":)" << recorder.P95RemuxMs()
            << R"(,"infer_count":)" << detector.InferCount()
            << R"(,"infer_total_ms":)" << detector.TotalInferMs()
            << R"(,"gate_skip_ratio":)" << detector.GateSkipRatio()
            << R"(,"rtf":)" << elapsed / (source.PositionNs() / 1e9)
            << R"(,"rss_peak_kb":)" << PeakKb()
            << R"(,"realtime":)" << (opts.realtime ? "true" : "false")
            << R"(,"hop_sec":)" << opts.config.hop_sec
            << R"(,"onset":)" << opts.config.fsm.onset_threshold
            << R"(,"offset":)" << opts.config.fsm.offset_threshold
            << R"(,"video_codec":")" << source.Codec() << R"("})" << '\n';
    std::ofstream file;
    file.exceptions(std::ios::failbit | std::ios::badbit);
    file.open(dir / "summary.json");
    file << summary.str();
    file.close();
    std::cout << summary.str();
    return events.size() == recorder.CompletedEvents() ? 0 : 1;
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 2;
}
