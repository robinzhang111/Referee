#include "edge/media/mp4_replay_feeder.hpp"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <iomanip>
#include <sstream>
#include <thread>
#ifdef _WIN32
#include <process.h>
#else
#include <spawn.h>
#include <sys/wait.h>
#include <unistd.h>
#endif

namespace edge::media {
namespace fs = std::filesystem;
namespace {
using Clock = std::chrono::steady_clock;
void Run(std::vector<std::string> args) {
    const auto exe = fs::u8path(args.front());
#ifdef _WIN32
    std::vector<std::wstring> wide;
    for (const auto& arg : args) {
        if (arg.find('"') != std::string::npos) throw std::invalid_argument("invalid path");
        wide.push_back(L'"' + fs::u8path(arg).wstring() + L'"');
    }
    std::vector<const wchar_t*> argv;
    for (auto& arg : wide) argv.push_back(arg.c_str());
    argv.push_back(nullptr);
    if (_wspawnvp(_P_WAIT, exe.c_str(), argv.data()) == 0) return;
#else
    std::vector<char*> argv;
    for (auto& arg : args) argv.push_back(arg.data());
    argv.push_back(nullptr);
    pid_t pid;
    if (!posix_spawnp(&pid, argv[0], nullptr, nullptr, argv.data(), environ)) {
        int status;
        while (waitpid(pid, &status, 0) < 0)
            if (errno != EINTR) throw std::runtime_error("waitpid failed");
        if (WIFEXITED(status) && WEXITSTATUS(status) == 0) return;
    }
#endif
    throw std::runtime_error("failed to run " + args.front());
}

// FFmpeg may insert LIST or JUNK chunks before the PCM payload.
void SeekPcm(std::ifstream& wav) {
    char header[12];
    if (!wav.read(header, 12) || std::string(header, 4) != "RIFF" || std::string(header + 8, 4) != "WAVE")
        throw std::runtime_error("invalid PCM WAV");
    while (wav.read(header, 8)) {
        const auto* bytes = reinterpret_cast<const unsigned char*>(header + 4);
        const uint32_t length = bytes[0] | (bytes[1] << 8) | (bytes[2] << 16) | (uint32_t(bytes[3]) << 24);
        if (std::string(header, 4) == "data") {
            if (!length || length % 2) break;
            return;
        }
        wav.seekg(int64_t(length) + (length & 1), std::ios::cur);
    }
    throw std::runtime_error("missing PCM payload");
}

class ReplayRemuxer final : public IMp4Remuxer {
public:
    ReplayRemuxer(std::string exe, std::string source)
        : exe_(std::move(exe)), source_(std::move(source)) {}
    const char* BackendName() const override { return "ffmpeg_mp4_copy"; }
    bool Remux(const AlignedClipSnapshot& clip, const std::string& path,
               double* elapsed, std::string* error) override {
        auto start = Clock::now();
        // Raw Annex-B loses the source composition offsets. Seek to the ring's
        // exact keyframe and copy the original packets, including compressed audio.
        const auto& first = clip.video.front();
        const auto duration = clip.clip_end_monotonic_ns - first.monotonic_ns;
        // MP4 seeks by DTS. Compensate reordering so the selected IDR starts at PTS zero.
        const auto shift_us = std::max<int64_t>(0, first.pts_us - first.dts_us);
        auto seconds = [](int64_t us) {
            std::ostringstream value;
            value << std::fixed << std::setprecision(6) << us / 1e6;
            return value.str();
        };
        try {
            Run({exe_, "-nostdin", "-v", "error", "-n", "-ss", seconds(first.pts_us + shift_us),
                 "-itsoffset", seconds(shift_us),
                 "-i", source_, "-t", seconds(duration / 1000), "-map", "0:v:0",
                 "-map", "0:a:0", "-c", "copy",
                 // Packet drop only: cap decode-order packets at the captured ring boundary.
                 "-bsf:v", "noise=drop='gte(n," + std::to_string(clip.video.size()) + ")'",
                 "-movflags", "+faststart", path});
        } catch (const std::exception& e) {
            *error = e.what();
            return false;
        }
        *elapsed = std::chrono::duration<double, std::milli>(Clock::now() - start).count();
        return true;
    }
private:
    std::string exe_, source_;
};
}

std::unique_ptr<IMp4Remuxer> MakeReplayRemuxer(std::string ffmpeg, std::string source) {
    return std::make_unique<ReplayRemuxer>(std::move(ffmpeg), std::move(source));
}

Mp4ReplayFeeder::Mp4ReplayFeeder(const fs::path& source, const fs::path& temp_root,
                                 std::string ffmpeg, bool realtime) : realtime_(realtime) {
    if (!fs::is_regular_file(source)) throw std::invalid_argument("missing MP4");
    auto dir = temp_root / ("edge-replay-" + std::to_string(Clock::now().time_since_epoch().count()));
    if (!fs::create_directory(dir)) throw std::runtime_error("cannot create replay directory");
    try {
        auto probe = fs::u8path(ffmpeg).parent_path() / "ffprobe";
        Run({probe.u8string(), "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=codec_name,width,height,avg_frame_rate", "-of", "csv=p=0",
             "-o", (dir / "info").u8string(), source.u8string()});
        std::ifstream info(dir / "info");
        std::string line;
        std::getline(info, line);
        std::replace(line.begin(), line.end(), ',', ' ');
        double num, den;
        char slash;
        if (!(std::istringstream(line) >> codec_ >> width_ >> height_ >> num >> slash >> den) ||
            slash != '/' || num <= 0 || den <= 0 || (codec_ != "h264" && codec_ != "hevc"))
            throw std::runtime_error("expected H.264 or HEVC with valid frame rate");
        fps_ = num / den;
        // The tee muxer indexes exactly the same Annex-B bytes, including injected parameter sets.
        const auto root = dir.generic_u8string();
        if (root.find_first_of("|'") != std::string::npos) throw std::invalid_argument("invalid temp path");
        Run({ffmpeg, "-nostdin", "-v", "error", "-n", "-i", source.u8string(), "-map", "0:v:0",
             "-c:v", "copy", "-bsf:v", codec_ + "_mp4toannexb", "-f", "tee",
             "[f=" + codec_ + "]" + root + "/video|[f=framecrc]" + root + "/packets",
             "-map", "0:a:0", "-af", "aresample=16000:async=1:first_pts=0",
             "-ac", "1", "-c:a", "pcm_s16le", "-f", "wav", (dir / "pcm.wav").u8string()});
        index_.open(dir / "packets");
        video_.open(dir / "video", std::ios::binary);
        audio_.open(dir / "pcm.wav", std::ios::binary);
        if (!index_ || !video_ || !audio_)
            throw std::runtime_error("missing replay streams");
        SeekPcm(audio_);
        size_t total = 0;
        while (true) {
            NextVideo();
            if (!bytes_) break;
            total += bytes_;
            if (next_.is_keyframe) {
                max_gop_ = std::max(max_gop_, (next_.pts_us - last_key_us_) / 1e6);
                last_key_us_ = next_.pts_us;
            }
        }
        if (!total || total != fs::file_size(dir / "video")) throw std::runtime_error("packet index mismatch");
        max_gop_ = std::max(max_gop_, (next_.pts_us - last_key_us_) / 1e6);
        index_.clear();
        index_.seekg(0);
        next_ = {};
        NextVideo();
        scratch_ = dir;
    } catch (...) {
        index_.close();
        video_.close();
        audio_.close();
        std::error_code ec;
        fs::remove_all(dir, ec);
        throw;
    }
}

Mp4ReplayFeeder::~Mp4ReplayFeeder() {
    index_.close();
    video_.close();
    audio_.close();
    std::error_code ec;
    fs::remove_all(scratch_, ec);
}

void Mp4ReplayFeeder::NextVideo() {
    bytes_ = 0;
    std::string line;
    while (std::getline(index_, line)) {
        if (line.empty()) continue;
        if (line.front() == '#') {
            if (line.rfind("#tb 0:", 0) == 0) {
                auto split = line.find('/');
                tick_us_ = 1e6 * std::stod(line.substr(6)) / std::stod(line.substr(split + 1));
            }
            continue;
        }
        std::replace(line.begin(), line.end(), ',', ' ');
        int stream;
        int64_t dts, pts, duration;
        if (!(std::istringstream(line) >> stream >> dts >> pts >> duration >> bytes_) ||
            !bytes_ || bytes_ > 64 * 1024 * 1024 || !(tick_us_ > 0))
            throw std::runtime_error("bad packet index");
        next_.pts_us = std::llround(pts * tick_us_);
        next_.dts_us = std::llround(dts * tick_us_);
        // Preserve decode order even when B-frames have earlier presentation times.
        next_.monotonic_ns = std::max(next_.monotonic_ns, next_.pts_us * int64_t(1000));
        const auto flags = line.find("F=");
        next_.is_keyframe = flags == std::string::npos || (std::stoul(line.substr(flags+2), nullptr, 0) & 1);
        return;
    }
}

bool Mp4ReplayFeeder::Read(EncodedPacket& packet) {
    using namespace std::chrono;
    if (!start_ns_) start_ns_ = duration_cast<nanoseconds>(Clock::now().time_since_epoch()).count();
    if (audio_.peek() == EOF && !audio_.eof()) throw std::runtime_error("audio read failed");
    if (audio_.eof() && !bytes_) return false;
    if (bytes_ && (audio_.eof() || next_.monotonic_ns <= (samples_ + 160) * 62500)) {
        next_.data.resize(bytes_);
        if (!video_.read(reinterpret_cast<char*>(next_.data.data()), bytes_))
            throw std::runtime_error("short video read");
        position_ns_ = std::max(position_ns_, next_.monotonic_ns);
        packet = std::move(next_);
        NextVideo();
    } else {
        packet.track = MediaTrack::kAudioPcm16;
        packet.is_keyframe = false;
        packet.data.resize(320);
        audio_.read(reinterpret_cast<char*>(packet.data.data()), 320);
        if (!audio_.gcount() || audio_.gcount() % 2) throw std::runtime_error("bad PCM");
        packet.data.resize(audio_.gcount());
        packet.monotonic_ns = samples_ * 62500;
        packet.pts_us = packet.dts_us = packet.monotonic_ns / 1000;
        samples_ += audio_.gcount() / 2;
        position_ns_ = std::max(position_ns_, samples_ * 62500);
    }
    packet.monotonic_ns += start_ns_;
    if (realtime_)
        std::this_thread::sleep_until(Clock::time_point(duration_cast<Clock::duration>(
            nanoseconds(start_ns_ + position_ns_))));
    return true;
}
} // namespace edge::media
