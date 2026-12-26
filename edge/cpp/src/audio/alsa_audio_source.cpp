#include "edge/audio_source.hpp"
#ifdef EDGE_ENABLE_ALSA
#include <alsa/asoundlib.h>
#include <algorithm>
#include <chrono>

namespace edge {
bool AlsaAudioSource::Open() {
    Close();
    snd_pcm_t* pcm = nullptr;
    if (snd_pcm_open(&pcm, device_.c_str(), SND_PCM_STREAM_CAPTURE, 0) < 0) return false;
    handle_ = pcm;
    if (snd_pcm_set_params(pcm, SND_PCM_FORMAT_S16_LE, SND_PCM_ACCESS_RW_INTERLEAVED,
                           1, 16000, 0, 40000) < 0) {
        Close();
        return false;
    }
    return true;
}

size_t AlsaAudioSource::Read(float* dst, size_t count, int64_t* timestamp) {
    using namespace std::chrono;
    auto* pcm = static_cast<snd_pcm_t*>(handle_);
    if (!pcm || !count) return 0;
    int16_t samples[512];
    auto n = snd_pcm_readi(pcm, samples, std::min<size_t>(count, 512));
    if (n < 0 && snd_pcm_recover(pcm, int(n), 1) >= 0)
        n = snd_pcm_readi(pcm, samples, std::min<size_t>(count, 512));
    if (n <= 0) return 0;
    if (timestamp) *timestamp = duration_cast<nanoseconds>(
        steady_clock::now().time_since_epoch()).count() - n * 62500LL;
    for (int i = 0; i < n; ++i) dst[i] = samples[i] / 32768.f;
    return n;
}

void AlsaAudioSource::Close() {
    if (handle_) snd_pcm_close(static_cast<snd_pcm_t*>(handle_));
    handle_ = nullptr;
}
} // namespace edge
#endif
