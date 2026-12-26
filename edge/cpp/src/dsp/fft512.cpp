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

void Fft512::Butterflies(std::complex<double>* x) const {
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
}

void Fft512::ForwardReal(const float* time_512, float* out_re_257, float* out_im_257) const {
    std::complex<double> x[512];
    for (int i = 0; i < 512; ++i) x[reverse_[i]] = time_512[i];
    Butterflies(x);
    for (int k = 0; k <= 256; ++k) {
        out_re_257[k] = float(x[k].real());
        out_im_257[k] = float(x[k].imag());
    }
}

void Fft512::InverseReal(const float* in_re_257, const float* in_im_257, float* out_time_512) const {
    // For real output, IFFT(X) = real(FFT(conj(X))) / 512.
    std::complex<double> x[512];
    x[reverse_[0]] = in_re_257[0];
    x[reverse_[256]] = in_re_257[256];
    for (int k = 1; k < 256; ++k) {
        x[reverse_[k]] = {in_re_257[k], -in_im_257[k]};
        x[reverse_[512 - k]] = {in_re_257[k], in_im_257[k]};
    }
    Butterflies(x);
    for (int i = 0; i < 512; ++i) out_time_512[i] = float(x[i].real() / 512);
}
} // namespace edge
