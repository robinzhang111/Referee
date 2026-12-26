#include "edge/media/video_source.hpp"
#ifdef EDGE_ENABLE_MPP
namespace edge::media {
bool MppVideoSource::Open() {
    Close();
    if (!next_ || mpp_create(&ctx_, &api_) != MPP_OK) return false;
    MppEncHeaderMode mode = MPP_ENC_HEADER_MODE_EACH_IDR;
    MppEncCfg cfg = nullptr;
    bool ok = mpp_init(ctx_, MPP_CTX_ENC, MPP_VIDEO_CodingAVC) == MPP_OK &&
              mpp_enc_cfg_init(&cfg) == MPP_OK &&
              api_->control(ctx_, MPP_ENC_GET_CFG, cfg) == MPP_OK &&
              mpp_enc_cfg_set_s32(cfg, "prep:width", width_) == MPP_OK &&
              mpp_enc_cfg_set_s32(cfg, "prep:height", height_) == MPP_OK &&
              mpp_enc_cfg_set_s32(cfg, "prep:hor_stride", (width_ + 15) & ~15) == MPP_OK &&
              mpp_enc_cfg_set_s32(cfg, "prep:ver_stride", (height_ + 15) & ~15) == MPP_OK &&
              mpp_enc_cfg_set_s32(cfg, "prep:format", MPP_FMT_YUV420SP) == MPP_OK &&
              mpp_enc_cfg_set_s32(cfg, "rc:fps_in_num", fps_) == MPP_OK &&
              mpp_enc_cfg_set_s32(cfg, "rc:fps_out_num", fps_) == MPP_OK &&
              mpp_enc_cfg_set_s32(cfg, "rc:gop", fps_) == MPP_OK &&
              api_->control(ctx_, MPP_ENC_SET_CFG, cfg) == MPP_OK &&
              api_->control(ctx_, MPP_ENC_SET_HEADER_MODE, &mode) == MPP_OK;
    if (cfg) mpp_enc_cfg_deinit(cfg);
    if (!ok) Close();
    return ok;
}

bool MppVideoSource::ReadPacket(EncodedPacket& out) {
    MppPacket packet = nullptr;
    if (!ctx_) return false;
    auto frame = next_();
    if (!frame || api_->encode_put_frame(ctx_, frame) != MPP_OK ||
        api_->encode_get_packet(ctx_, &packet) != MPP_OK || !packet) return false;
    auto bytes = static_cast<uint8_t*>(mpp_packet_get_pos(packet));
    auto size = mpp_packet_get_length(packet);
    out = {};
    if (size) out.data.assign(bytes, bytes + size);
    out.pts_us = mpp_packet_get_pts(packet);
    out.dts_us = mpp_packet_get_dts(packet);
    out.monotonic_ns = out.pts_us * 1000;
    for (size_t i = 3; i < size; ++i)
        if (bytes[i-3] == 0 && bytes[i-2] == 0 && bytes[i-1] == 1 && (bytes[i] & 31) == 5)
            out.is_keyframe = true;
    mpp_packet_deinit(&packet);
    return size != 0;
}

void MppVideoSource::Close() {
    if (ctx_) mpp_destroy(ctx_);
    ctx_ = nullptr;
}
}
#endif
