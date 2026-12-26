#include "edge/media/event_recorder.hpp"
#include "edge/perf_probe.hpp"
#include <algorithm>
#include <cmath>
#include <iostream>

using namespace edge::media;

#ifdef _WIN32
int wmain(int argc, wchar_t** argv) try {
#else
int main(int argc, char** argv) try {
#endif
    std::string dir = "events", ffmpeg = "ffmpeg";
    double duration = 15, interval = 5, mb = 12;
    for (int i = 1; i < argc; i += 2) {
        if (i + 1 == argc) throw std::invalid_argument("missing argument");
        auto key = std::filesystem::path(argv[i]).u8string();
        auto value = std::filesystem::path(argv[i+1]).u8string();
        if (key == "--out-dir") dir = value;
        else if (key == "--ffmpeg-path") ffmpeg = value;
        else {
            size_t pos;
            double n = std::stod(value, &pos);
            if (pos != value.size() || !std::isfinite(n) || n <= 0)
                throw std::invalid_argument("invalid " + key);
            if (key == "--duration-sec") duration = n;
            else if (key == "--trigger-interval-sec") interval = n;
            else if (key == "--gop-max-mb") mb = n;
            else throw std::invalid_argument("unknown " + key);
        }
    }
    if (interval < .01 || duration > 86400 * 365 || mb > 4096)
        throw std::invalid_argument("interval, duration or GOP budget out of range");

    auto rss = [] { return edge::PerfProbe(0).Summary("media", false, 0).rss_kb; };
    auto initial = rss();
    std::unique_ptr<IMp4Remuxer> backend;
#ifdef EDGE_ENABLE_AVFORMAT
    if (ffmpeg == "ffmpeg") backend = std::make_unique<AvFormatRemuxer>();
#endif
    if (!backend) backend = std::make_unique<FfmpegCliRemuxer>(ffmpeg);
    AsyncEventRecorder recorder(std::filesystem::u8path(dir), std::move(backend));
    GopRingBuffer video({10., size_t(mb * 1024 * 1024)});
    AudioPacketRingBuffer audio;
    MonotonicEventAligner aligner(video, audio);
    using Clock = std::chrono::steady_clock;
    auto start = Clock::now();
    auto base = std::chrono::duration_cast<std::chrono::nanoseconds>(start.time_since_epoch()).count();
    MockH264VideoSource source(30, 30, 33333, {}, base);
    if (!source.Open()) throw std::runtime_error("video open failed");
    size_t peak = 0, enqueued = 0, missed = 0;
    // Only capture complete windows when possible. Short smoke runs use available context.
    double pre = std::min(5., duration / 2), post = pre;
    double first = std::max(pre, interval);
    if (first + post > duration) first = pre;
    int64_t frame = 0;
    size_t index = 0;
    const auto ticks = std::llround(duration * 100);
    for (int64_t tick = 0; tick <= ticks; ++tick) {
        std::this_thread::sleep_until(start + std::chrono::milliseconds(tick * 10));
        while (frame * 100 <= tick * source.Fps()) {
            EncodedPacket pkt;
            if (!source.ReadPacket(pkt)) throw std::runtime_error("video read failed");
            video.Push(std::move(pkt));
            ++frame;
        }
        peak = std::max(peak, video.CurrentBytes());
        if (tick < ticks) {
            EncodedPacket pcm{MediaTrack::kAudioPcm16, std::vector<uint8_t>(320),
                              base + tick * 10000000, tick * 10000, tick * 10000};
            if (tick % 100 < 15) {
                for (int i = 0; i < 160; ++i) {
                    int16_t sample = int16_t(8000 * std::sin(i * 2 * 3.141592653589793 * 3200 / 16000));
                    pcm.data[2*i] = uint8_t(sample);
                    pcm.data[2*i+1] = uint8_t(sample >> 8);
                }
            }
            audio.Push(std::move(pcm));
        }
        const double t = first + index * interval;
        if (std::llround((t + post) * 100) != tick) continue;
        auto ns = base + std::llround(t * 1e9);
        ClipRequest req{"event_" + std::to_string(ns), {ns, t, t + .15, .95f}, pre, post};
        AlignedClipSnapshot clip;
        if (!aligner.AlignForTrigger(req.trigger, pre, post, clip)) ++missed;
        else if (recorder.Enqueue(std::move(req), std::move(clip))) ++enqueued;
        ++index;
    }
    recorder.Stop();
    std::cout << R"({"rss_start_kb":)" << initial << R"(,"rss_end_kb":)" << rss()
              << R"(,"enqueued":)" << enqueued << R"(,"completed":)" << recorder.CompletedEvents()
              << R"(,"dropped":)" << recorder.DroppedEvents() + missed
              << R"(,"failed":)" << recorder.FailedEvents()
              << R"(,"remux_mean_ms":)" << recorder.MeanRemuxMs()
              << R"(,"remux_p95_ms":)" << recorder.P95RemuxMs()
              << R"(,"gop_peak_bytes":)" << peak << "}\n";
    return recorder.CompletedEvents() == index && index ? 0 : 1;
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 2;
}
