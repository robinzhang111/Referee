#include "edge/media/event_recorder.hpp"
#include <fstream>
#ifdef _WIN32
#include <process.h>
#else
#include <spawn.h>
#include <sys/wait.h>
#include <unistd.h>
#endif

namespace edge::media {
namespace {
bool run(std::vector<std::string> args) {
#ifdef _WIN32
    std::vector<std::wstring> wide;
    for (const auto& arg : args) {
        if (arg.find('"') != std::string::npos) return false;
        wide.push_back(L'"' + std::filesystem::u8path(arg).wstring() + L'"');
    }
    std::vector<const wchar_t*> argv;
    for (auto& arg : wide) argv.push_back(arg.c_str());
    argv.push_back(nullptr);
    return _wspawnvp(_P_WAIT, std::filesystem::u8path(args.front()).c_str(), argv.data()) == 0;
#else
    std::vector<char*> argv;
    for (auto& arg : args) argv.push_back(arg.data());
    argv.push_back(nullptr);
    pid_t pid;
    if (posix_spawnp(&pid, argv[0], nullptr, nullptr, argv.data(), environ)) return false;
    int status;
    while (waitpid(pid, &status, 0) < 0)
        if (errno != EINTR) return false;
    return WIFEXITED(status) && WEXITSTATUS(status) == 0;
#endif
}

void writePackets(const std::string& path, const std::vector<EncodedPacket>& packets) {
    std::ofstream file;
    file.exceptions(std::ios::badbit | std::ios::failbit);
    file.open(std::filesystem::u8path(path), std::ios::binary);
    for (auto& pkt : packets)
        file.write(reinterpret_cast<const char*>(pkt.data.data()), pkt.data.size());
    file.close();
}
}

bool FfmpegCliRemuxer::Remux(const AlignedClipSnapshot& clip, const std::string& path,
                              double* elapsed, std::string* error) {
    auto start = std::chrono::steady_clock::now();
    auto video = path + ".h264", audio = path + ".pcm";
    bool ok = false;
    try {
        if (clip.video.empty() || !clip.video.front().is_keyframe || clip.audio.empty() || clip.fps <= 0)
            throw std::invalid_argument("invalid clip");
        writePackets(video, clip.video);
        writePackets(audio, clip.audio);
        ok = run({executable_, "-nostdin", "-v", "error", "-n", "-fflags", "+genpts",
                  "-r", std::to_string(clip.fps), "-f", "h264", "-i", video,
                  "-itsoffset", std::to_string(clip.av_skew_ms / 1000),
                  "-f", "s16le", "-ar", "16000", "-ac", "1", "-i", audio,
                  "-c:v", "copy", "-c:a", "aac", "-movflags", "+faststart", path});
        if (!ok && error) *error = "ffmpeg remux failed";
    } catch (const std::exception& e) {
        if (error) *error = e.what();
    }
    std::error_code ec;
    std::filesystem::remove(std::filesystem::u8path(video), ec);
    std::filesystem::remove(std::filesystem::u8path(audio), ec);
    if (elapsed) *elapsed = std::chrono::duration<double, std::milli>(
        std::chrono::steady_clock::now() - start).count();
    return ok;
}
}
