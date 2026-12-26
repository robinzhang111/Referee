#pragma once
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <string>
#include <vector>

namespace edge {
struct PerfStats {
    std::string backend;
    bool gate;
    size_t windows, inferences;
    double mean_ms, p50_ms, p95_ms, p99_ms, rtf, gate_skip_ratio;
    size_t rss_kb;
};

class PerfProbe {
public:
    explicit PerfProbe(size_t windows) { times_.reserve(windows); }
    void Record(double microseconds, double audio_sec, bool inferred);
    PerfStats Summary(const char* backend, bool gate, double skip_ratio);
    static void Export(const std::filesystem::path& dir, const std::vector<PerfStats>& rows);
private:
    std::vector<double> times_;
    double total_us_ = 0, audio_sec_ = 0;
    size_t inferences_ = 0;
};
} // namespace edge
