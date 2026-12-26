#include "edge/audio_source.hpp"
#include "edge/frontend_gate.hpp"
#include "edge/inference_engine.hpp"
#include "edge/perf_probe.hpp"
#include "edge/spsc_ring_buffer.hpp"
#include "edge/streaming_mel.hpp"
#include "edge/trigger_fsm.hpp"
#include <atomic>
#include <memory>
#include <array>
#include <chrono>
#include <cmath>
#include <iostream>
#include <stdexcept>
#include <thread>

namespace {
using namespace edge;
constexpr size_t kHop = 160, kFrames = 1000;
struct Packet {
    float pcm[kHop]{};
    int64_t ns = 0;
    size_t samples = 0;
    bool last = false;
};

std::unique_ptr<IInferenceEngine> Create(const std::string& backend) {
    if (backend == "mock") return std::make_unique<MockInferenceEngine>();
#ifdef EDGE_ENABLE_ORT
    if (backend == "onnx") return std::make_unique<OnnxInferenceEngine>();
#endif
#ifdef EDGE_ENABLE_RKNN
    if (backend == "rknn") return std::make_unique<RknnInferenceEngine>();
#endif
    throw std::invalid_argument("Backend unavailable: " + backend);
}

struct Pipeline {
    FrontendGate gate;
    StreamingMelExtractor extractor;
    HysteresisTriggerFsm fsm;
    std::array<float, kMelSize> mel;
    std::array<float, kLogitsSize> logits;
    std::vector<TriggerEvent> events;
    PerfProbe probe;
    size_t samples = 0, frames = 0, offset = 0;
    int64_t start_ns = 0;
    bool awake = false;
    double elapsed_us = 0;

    Pipeline(bool enabled, size_t windows) : gate({enabled}), probe(windows) {
        events.reserve(windows * kLogitsSize);
    }

    void Append(const float* pcm) {
        float features[256];
        size_t n = pcm ? extractor.PushSamples(pcm, kHop, features, 2) : extractor.Flush(features, 2);
        for (size_t i = 0; i < n; ++i, ++frames)
            for (size_t b = 0; b < 128; ++b)
                mel[b * kFrames + frames] = features[i * 128 + b];
    }

    bool Consume(const Packet& packet, IInferenceEngine& engine) {
        using namespace std::chrono;
        const auto begin = steady_clock::now();
        if (!samples) start_ns = packet.ns;
        float filtered[kHop];
        const bool pass = gate.ProcessFrame(packet.pcm, packet.samples, filtered);
        awake |= pass;
        // Use the high-pass signal for VAD only. Keep the trained model's PCM context intact.
        Append(packet.pcm);
        samples += packet.samples;
        const bool complete = samples == kHop * kFrames || packet.last;
        if (complete) {
            if (awake) {
                for (size_t i = (samples + kHop - 1) / kHop; i < kFrames; ++i) {
                    const float zero[kHop]{};
                    Append(zero);
                }
                Append(nullptr);
                if (frames != kFrames || !engine.Infer(mel.data(), mel.size(), logits.data(), logits.size()))
                    return false;
            } else {
                extractor.Reset();
            }
            for (size_t i = 0; i * 640 < samples; ++i) {
                const float prob = awake ? 1.f / (1 + std::exp(-logits[i])) : 0;
                fsm.Update((offset + i * 640) / 16000., start_ns + i * 40000000LL, prob, events);
            }
        }
        elapsed_us += duration<double, std::micro>(steady_clock::now() - begin).count();
        if (complete) {
            probe.Record(elapsed_us, samples / 16000., awake);
            offset += samples;
            samples = frames = 0;
            elapsed_us = 0;
            awake = false;
        }
        return true;
    }
};

PerfStats Run(const std::string& path, IInferenceEngine& engine, bool enabled) {
    WavAudioSource wav(path);
    if (!wav.Open()) throw std::runtime_error("Expected mono 16000 Hz PCM16 WAV");
    SpscRingBuffer<Packet> queue(1024);
    Pipeline pipeline(enabled, (wav.NumSamples() + 159999) / 160000);
    std::atomic<bool> stop{false};
    std::thread producer([&] {
        size_t remaining = wav.NumSamples();
        while (remaining && !stop.load()) {
            Packet packet;
            packet.samples = wav.Read(packet.pcm, kHop, &packet.ns);
            remaining -= packet.samples;
            packet.last = !remaining;
            while (!queue.Push(packet)) {
                if (stop.load()) return;
                std::this_thread::yield();
            }
        }
    });
    bool ok = true;
    Packet packet;
    while (true) {
        if (!queue.Pop(packet)) {
            std::this_thread::yield();
            continue;
        }
        if (!pipeline.Consume(packet, engine)) {
            ok = false;
            stop.store(true);
            break;
        }
        if (packet.last) break;
    }
    producer.join();
    if (!ok) throw std::runtime_error("Inference failed");
    pipeline.fsm.Flush(pipeline.events);
    for (const auto& event : pipeline.events)
        std::cout << "gate=" << (enabled ? "on" : "off") << " trigger_monotonic_ns="
                  << event.trigger_monotonic_ns << " onset_sec=" << event.onset_sec
                  << " end_sec=" << event.end_sec << " peak_prob=" << event.peak_prob << '\n';
    return pipeline.probe.Summary(engine.BackendName(), enabled, pipeline.gate.SkipRatio());
}
} // namespace

#ifdef _WIN32
int wmain(int argc, wchar_t** argv) try {
#else
int main(int argc, char** argv) try {
#endif
    std::string wav, model, backend = "mock", gate = "on", dir = ".";
    for (int i = 1; i < argc; i += 2) {
        const auto key = std::filesystem::path(argv[i]).u8string();
        if (i + 1 == argc) throw std::invalid_argument("Missing value for " + key);
        const auto value = std::filesystem::path(argv[i + 1]).u8string();
        if (key == "--wav") wav = value;
        else if (key == "--model") model = value;
        else if (key == "--backend") backend = value;
        else if (key == "--gate") gate = value;
        else if (key == "--perf-out") dir = value;
        else throw std::invalid_argument("Unknown option " + key);
    }
    if (wav.empty() || (gate != "on" && gate != "off" && gate != "both"))
        throw std::invalid_argument("--wav FILE [--backend mock|onnx|rknn] [--model FILE] "
                                    "[--gate on|off|both] [--perf-out DIR]");
    auto engine = Create(backend);
    if (!engine->Init({model})) throw std::runtime_error("Failed to initialize " + backend);
    std::vector<PerfStats> rows;
    if (gate != "on") rows.push_back(Run(wav, *engine, false));
    if (gate != "off") rows.push_back(Run(wav, *engine, true));
    PerfProbe::Export(std::filesystem::u8path(dir), rows);
    return 0;
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
}
