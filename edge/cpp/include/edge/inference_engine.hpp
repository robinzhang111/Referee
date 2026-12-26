#pragma once
#include <cstddef>
#include <memory>
#include <string>
#include <vector>

namespace edge {
constexpr size_t kMelSize = 128 * 1000, kLogitsSize = 250;
struct EngineConfig {
    std::string model_path;
    std::vector<float> mock_logits;
};

class IInferenceEngine {
public:
    virtual ~IInferenceEngine() = default;
    virtual bool Init(const EngineConfig&) = 0;
    virtual bool Infer(const float* mel, size_t mel_size, float* logits, size_t logits_size) = 0;
    virtual const char* BackendName() const = 0;
};

class MockInferenceEngine final : public IInferenceEngine {
public:
    bool Init(const EngineConfig&) override;
    bool Infer(const float*, size_t, float*, size_t) override;
    const char* BackendName() const override { return "mock"; }
private:
    std::vector<float> curve_;
};

#ifdef EDGE_ENABLE_ORT
class OnnxInferenceEngine final : public IInferenceEngine {
public:
    OnnxInferenceEngine();
    ~OnnxInferenceEngine() override;
    bool Init(const EngineConfig&) override;
    bool Infer(const float*, size_t, float*, size_t) override;
    const char* BackendName() const override { return "onnx"; }
private:
    struct Session;
    std::unique_ptr<Session> session_;
};
#endif

#ifdef EDGE_ENABLE_RKNN
class RknnInferenceEngine final : public IInferenceEngine {
public:
    RknnInferenceEngine();
    ~RknnInferenceEngine() override;
    bool Init(const EngineConfig&) override;
    bool Infer(const float*, size_t, float*, size_t) override;
    const char* BackendName() const override { return "rknn"; }
private:
    struct Context;
    std::unique_ptr<Context> context_;
};
#endif
} // namespace edge
