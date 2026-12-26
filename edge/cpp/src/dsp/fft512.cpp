#include "fft512.hpp"
#include <cmath>

namespace edge {
Fft512::Fft512() {
    for (int i = 0; i < 512; ++i)
        reverse_[i] = (reverse_[i >> 1] >> 1) | ((i & 1) << 8);
    for (int i = 0; i < 256; ++i)
        roots_[i] = std::polar(1.0, -2 * std::acos(-1.) * i / 512);
}

void Fft512::Power(const float* input, double* power) const {
    std::complex<double> x[512];
    for (int i = 0; i < 512; ++i) x[reverse_[i]] = input[i];
    for (int half = 1; half < 512; half *= 2) {
        for (int start = 0; start < 512; start += 2 * half) {
            for (int j = 0; j < half; ++j) {
                auto& a = x[start + j];
                auto& b = x[start + j + half];
                const auto odd = roots_[j * (256 / half)] * b;
                b = a - odd;
                a += odd;
            }
        }
    }
    for (int i = 0; i <= 256; ++i) power[i] = std::norm(x[i]);
}
} // namespace edge
