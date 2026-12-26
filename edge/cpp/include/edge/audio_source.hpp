#pragma once
#include <cstddef>
#include <cstdint>
#include <string>
#include <utility>
#include <vector>

namespace edge {
struct AudioChunk {
    const float* data;
    size_t num_samples;
    int64_t monotonic_ns;
};

class IAudioSource {
public:
    virtual ~IAudioSource() = default;
    virtual bool Open() = 0;
    virtual size_t Read(float* dst, size_t max_samples, int64_t* out_monotonic_ns) = 0;
    virtual int SampleRate() const { return 16000; }
    virtual void Close() = 0;
};

class WavAudioSource final : public IAudioSource {
public:
    explicit WavAudioSource(std::string path, bool realtime_pacing = false)
        : path_(std::move(path)), paced_(realtime_pacing) {}
    bool Open() override;
    size_t Read(float*, size_t, int64_t*) override;
    void Close() override;
    size_t NumSamples() const { return pcm_.size(); }
private:
    std::string path_;
    bool paced_;
    std::vector<float> pcm_;
    size_t cursor_ = 0;
    int64_t start_ = 0;
};

#ifdef EDGE_ENABLE_ALSA
class AlsaAudioSource final : public IAudioSource {
public:
    explicit AlsaAudioSource(std::string device = "default") : device_(std::move(device)) {}
    ~AlsaAudioSource() override { Close(); }
    AlsaAudioSource(const AlsaAudioSource&) = delete;
    AlsaAudioSource& operator=(const AlsaAudioSource&) = delete;
    bool Open() override;
    size_t Read(float*, size_t, int64_t*) override;
    void Close() override;
private:
    std::string device_;
    void* handle_ = nullptr;
};
#endif
} // namespace edge
