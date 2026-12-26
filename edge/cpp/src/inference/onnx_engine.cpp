#include "edge/inference_engine.hpp"
#ifdef EDGE_ENABLE_ORT
#if defined(__MINGW32__) && !defined(_stdcall)
#define _stdcall __stdcall
#endif
#include <onnxruntime_c_api.h>
#include <algorithm>
#include <filesystem>

namespace edge {
struct OnnxInferenceEngine::Session {
    const OrtApi* api = OrtGetApiBase()->GetApi(ORT_API_VERSION);
    OrtEnv* env = nullptr;
    OrtSession* model = nullptr;
    OrtValue* x = nullptr;
    OrtValue* y = nullptr;
    float input[kMelSize], output[kLogitsSize];

    ~Session() {
        if (!api) return;
        api->ReleaseValue(y);
        api->ReleaseValue(x);
        api->ReleaseSession(model);
        api->ReleaseEnv(env);
    }

    bool Ok(OrtStatus* status) {
        if (!status) return true;
        api->ReleaseStatus(status);
        return false;
    }

    bool Open(const std::string& path) {
        if (!api || !Ok(api->CreateEnv(ORT_LOGGING_LEVEL_WARNING, "edge", &env))) return false;
        OrtSessionOptions* options = nullptr;
        if (!Ok(api->CreateSessionOptions(&options))) return false;
        const bool loaded = Ok(api->SetIntraOpNumThreads(options, 1)) &&
            Ok(api->CreateSession(env, std::filesystem::u8path(path).c_str(), options, &model));
        api->ReleaseSessionOptions(options);
        if (!loaded) return false;

        OrtMemoryInfo* memory = nullptr;
        if (!Ok(api->CreateCpuMemoryInfo(OrtArenaAllocator, OrtMemTypeDefault, &memory))) return false;
        const int64_t in_shape[]{1, 1, 128, 1000}, out_shape[]{1, 250, 1};
        const auto type = ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT;
        const bool bound = Ok(api->CreateTensorWithDataAsOrtValue(
            memory, input, sizeof(input), in_shape, 4, type, &x)) &&
            Ok(api->CreateTensorWithDataAsOrtValue(memory, output, sizeof(output), out_shape, 3, type, &y));
        api->ReleaseMemoryInfo(memory);
        return bound;
    }
};

OnnxInferenceEngine::OnnxInferenceEngine() = default;
OnnxInferenceEngine::~OnnxInferenceEngine() = default;

bool OnnxInferenceEngine::Init(const EngineConfig& config) {
    session_ = std::make_unique<Session>();
    if (session_->Open(config.model_path)) return true;
    session_.reset();
    return false;
}

bool OnnxInferenceEngine::Infer(const float* mel, size_t n, float* logits, size_t count) {
    if (!session_ || !mel || !logits || n != kMelSize || count != kLogitsSize) return false;
    auto& s = *session_;
    const char* input = "mel";
    const char* output = "logits";
    const OrtValue* tensor = s.x;
    std::copy_n(mel, n, s.input);
    if (!s.Ok(s.api->Run(s.model, nullptr, &input, &tensor, 1, &output, 1, &s.y))) return false;
    std::copy_n(s.output, count, logits);
    return true;
}
} // namespace edge
#endif
