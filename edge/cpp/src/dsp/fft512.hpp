#pragma once
#include <complex>

namespace edge {
class Fft512 {
public:
    Fft512();
    void Power(const float* input, double* power) const;
private:
    int reverse_[512]{};
    std::complex<double> roots_[256];
};
} // namespace edge
