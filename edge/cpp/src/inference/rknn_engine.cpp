#include "edge/inference_engine.hpp"
#ifdef EDGE_ENABLE_RKNN
#include <rknn_api.h>
#include <fstream>

namespace edge {
struct RknnInferenceEngine::Context {
    rknn_context handle = 0;
    ~Context() { if (handle) rknn_destroy(handle); }
};

RknnInferenceEngine::RknnInferenceEngine() = default;
RknnInferenceEngine::~RknnInferenceEngine() = default;

bool RknnInferenceEngine::Init(const EngineConfig& config) {
    context_.reset();
    std::ifstream model(config.model_path, std::ios::binary | std::ios::ate);
    const auto size = model.tellg();
    if (size <= 0 || size > UINT32_MAX) return false;
    std::vector<char> bytes(static_cast<size_t>(size));
    if (!model.seekg(0).read(bytes.data(), size)) return false;
    auto ctx = std::make_unique<Context>();
    if (rknn_init(&ctx->handle, bytes.data(), uint32_t(bytes.size()), 0, nullptr) != RKNN_SUCC)
        return false;
    rknn_input_output_num io{};
    rknn_tensor_attr in{}, out{};
    if (rknn_query(ctx->handle, RKNN_QUERY_IN_OUT_NUM, &io, sizeof(io)) != RKNN_SUCC ||
        io.n_input != 1 || io.n_output != 1 ||
        rknn_query(ctx->handle, RKNN_QUERY_INPUT_ATTR, &in, sizeof(in)) != RKNN_SUCC ||
        rknn_query(ctx->handle, RKNN_QUERY_OUTPUT_ATTR, &out, sizeof(out)) != RKNN_SUCC ||
        in.n_elems != kMelSize || out.n_elems != kLogitsSize) return false;
    context_ = std::move(ctx);
    return true;
}

bool RknnInferenceEngine::Infer(const float* mel, size_t n, float* logits, size_t count) {
    if (!context_ || !mel || !logits || n != kMelSize || count != kLogitsSize) return false;
    const auto handle = context_->handle;
    rknn_input input{};
    input.buf = const_cast<float*>(mel);
    input.type = RKNN_TENSOR_FLOAT32;
    input.fmt = RKNN_TENSOR_NCHW;
    input.size = n * sizeof(float);
    if (rknn_inputs_set(handle, 1, &input) != RKNN_SUCC || rknn_run(handle, nullptr) != RKNN_SUCC)
        return false;
    rknn_output output{};
    output.want_float = 1;
    output.is_prealloc = 1;
    output.buf = logits;
    output.size = count * sizeof(float);
    if (rknn_outputs_get(handle, 1, &output, nullptr) != RKNN_SUCC) return false;
    return rknn_outputs_release(handle, 1, &output) == RKNN_SUCC;
}
} // namespace edge
#endif
