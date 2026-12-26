#include "edge/audio_source.hpp"
#include <algorithm>
#include <chrono>
#include <fstream>
#include <filesystem>
#include <thread>

namespace edge {
namespace {
uint32_t Le32(const unsigned char* p) {
    return p[0] | (p[1] << 8) | (p[2] << 16) | (uint32_t(p[3]) << 24);
}
}

bool WavAudioSource::Open() {
    Close();
    std::ifstream file(std::filesystem::u8path(path_), std::ios::binary | std::ios::ate);
    const auto length = file.tellg();
    file.seekg(0);
    unsigned char header[16];
    if (!file.read(reinterpret_cast<char*>(header), 12) ||
        Le32(header) != 0x46464952 || Le32(header + 8) != 0x45564157) return false;
    const int64_t end = 8LL + Le32(header + 4);
    if (end > length) return false;
    bool format = false;
    while (file.tellg() + std::streamoff(8) <= end) {
        if (!file.read(reinterpret_cast<char*>(header), 8)) return false;
        const auto id = Le32(header), bytes = Le32(header + 4);
        const int64_t next = int64_t(file.tellg()) + bytes + (bytes & 1);
        if (next > end) return false;
        if (id == 0x20746d66) { // fmt
            if (bytes < 16 || !file.read(reinterpret_cast<char*>(header), 16) ||
                Le32(header) != 0x00010001 || Le32(header + 4) != 16000 ||
                Le32(header + 8) != 32000 || Le32(header + 12) != 0x00100002) return false;
            format = true;
        } else if (id == 0x61746164) { // data
            if (!format || !bytes || bytes % 2) return false;
            pcm_.resize(bytes / 2);
            for (auto& sample : pcm_) {
                if (!file.read(reinterpret_cast<char*>(header), 2)) {
                    Close();
                    return false;
                }
                sample = (header[0] + 256 * int(header[1]) - (header[1] >= 128 ? 65536 : 0)) / 32768.f;
            }
            return true;
        }
        if (!file.seekg(next)) return false;
    }
    return false;
}

size_t WavAudioSource::Read(float* dst, size_t count, int64_t* timestamp) {
    using namespace std::chrono;
    count = std::min(count, pcm_.size() - cursor_);
    if (!count) return 0;
    if (!cursor_) start_ = duration_cast<nanoseconds>(steady_clock::now().time_since_epoch()).count();
    if (timestamp) *timestamp = start_ + cursor_ * 62500LL;
    std::copy_n(pcm_.data() + cursor_, count, dst);
    cursor_ += count;
    if (paced_) std::this_thread::sleep_until(steady_clock::time_point(
        duration_cast<steady_clock::duration>(nanoseconds(start_ + cursor_ * 62500LL))));
    return count;
}

void WavAudioSource::Close() {
    pcm_.clear();
    cursor_ = 0;
}
} // namespace edge
