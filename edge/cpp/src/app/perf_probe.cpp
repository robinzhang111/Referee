#include "edge/perf_probe.hpp"
#include <algorithm>
#include <cmath>
#include <fstream>
#ifdef _WIN32
#include <windows.h>
#include <psapi.h>
#endif

namespace edge {
namespace {
size_t RssKb() {
#ifdef _WIN32
    PROCESS_MEMORY_COUNTERS counters{};
    if (GetProcessMemoryInfo(GetCurrentProcess(), &counters, sizeof(counters)))
        return counters.WorkingSetSize / 1024;
#elif defined(__linux__)
    std::ifstream status("/proc/self/status");
    std::string key;
    while (status >> key) {
        size_t rss;
        if (key == "VmRSS:" && status >> rss) return rss;
        std::getline(status, key);
    }
#endif
    return 0;
}
}

void PerfProbe::Record(double microseconds, double audio_sec, bool inferred) {
    times_.push_back(microseconds / 1000);
    total_us_ += microseconds;
    audio_sec_ += audio_sec;
    inferences_ += inferred;
}

PerfStats PerfProbe::Summary(const char* backend, bool gate, double skip_ratio) {
    std::sort(times_.begin(), times_.end());
    const auto n = times_.size();
    auto percentile = [&](double p) { return n ? times_[size_t(std::ceil(n * p)) - 1] : 0.; };
    return {backend, gate, n, inferences_, n ? total_us_ / n / 1000 : 0.,
            percentile(.50), percentile(.95), percentile(.99),
            audio_sec_ ? total_us_ / 1e6 / audio_sec_ : 0., skip_ratio, RssKb()};
}

void PerfProbe::Export(const std::filesystem::path& dir, const std::vector<PerfStats>& rows) {
    std::filesystem::create_directories(dir);
    std::ofstream json, md;
    json.exceptions(std::ios::failbit | std::ios::badbit);
    md.exceptions(std::ios::failbit | std::ios::badbit);
    json.open(dir / "perf_report.json");
    md.open(dir / "perf_report.md");
    json << "[\n";
    md << "| Backend | Gate | Windows | Inferences | Mean ms | P50 ms | P95 ms | P99 ms | RTF | Skip | RSS KB |\n"
          "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|\n";
    for (const auto& row : rows) {
        const char* mode = row.gate ? "on" : "off";
        if (&row != &rows.front()) json << ",\n";
        json << R"({"backend":")" << row.backend << R"(","gate":")" << mode
             << R"(","windows":)" << row.windows << R"(,"inferences":)" << row.inferences
             << R"(,"mean_ms":)" << row.mean_ms << R"(,"p50_ms":)" << row.p50_ms
             << R"(,"p95_ms":)" << row.p95_ms << R"(,"p99_ms":)" << row.p99_ms
             << R"(,"rtf":)" << row.rtf << R"(,"gate_skip_ratio":)" << row.gate_skip_ratio
             << R"(,"rss_kb":)" << row.rss_kb << "}";
        md << "| " << row.backend << " | " << mode << " | " << row.windows << " | "
           << row.inferences << " | " << row.mean_ms << " | " << row.p50_ms << " | "
           << row.p95_ms << " | " << row.p99_ms << " | " << row.rtf << " | "
           << row.gate_skip_ratio << " | " << row.rss_kb << " |\n";
    }
    json << "\n]\n";
    json.close();
    md.close();
}
} // namespace edge
