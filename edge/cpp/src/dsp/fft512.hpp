#pragma once
#include <complex>

namespace edge {
class Fft512 {
public:
    Fft512();
    void Power(const float* input, double* power) const;
    void ForwardReal(const float* time_512, float* out_re_257, float* out_im_257) const;
    void InverseReal(const float* in_re_257, const float* in_im_257, float* out_time_512) const;
private:
    void Butterflies(std::complex<double>* x) const;
    int reverse_[512]{};
    std::complex<double> roots_[256];
};
} // namespace edge
