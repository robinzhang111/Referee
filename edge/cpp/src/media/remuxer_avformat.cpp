#include "edge/media/event_recorder.hpp"
#ifdef EDGE_ENABLE_AVFORMAT
#include <algorithm>
#include <chrono>
extern "C" {
#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libavutil/channel_layout.h>
#include <libavutil/mem.h>
}
namespace edge::media {
bool AvFormatRemuxer::Remux(const AlignedClipSnapshot& clip, const std::string& path,
                             double* elapsed, std::string* error) {
    auto start = std::chrono::steady_clock::now();
    AVFormatContext* ctx = nullptr;
    AVPacket* pkt = av_packet_alloc();
    AVDictionary* options = nullptr;
    auto check = [](int rc) {
        if (rc >= 0) return;
        char msg[AV_ERROR_MAX_STRING_SIZE];
        av_strerror(rc, msg, sizeof(msg));
        throw std::runtime_error(msg);
    };
    bool ok = false;
    try {
        if (!pkt || clip.video.empty() || !clip.video.front().is_keyframe || clip.audio.empty() ||
            clip.fps <= 0) throw std::invalid_argument("invalid clip");
        check(avformat_alloc_output_context2(&ctx, nullptr, "mp4", path.c_str()));
        auto video = avformat_new_stream(ctx, nullptr);
        auto audio = avformat_new_stream(ctx, nullptr);
        if (!video || !audio) throw std::bad_alloc();
        video->time_base = {1, 90000};
        video->avg_frame_rate = {clip.fps, 1};
        auto v = video->codecpar;
        v->codec_type = AVMEDIA_TYPE_VIDEO;
        v->codec_id = AV_CODEC_ID_H264;
        v->width = clip.width;
        v->height = clip.height;
        // movenc converts Annex-B parameter sets to avcC and samples to length-prefixed NALs.
        const auto& first = clip.video.front();
        v->extradata_size = int(first.data.size());
        v->extradata = static_cast<uint8_t*>(av_mallocz(first.data.size() + AV_INPUT_BUFFER_PADDING_SIZE));
        if (!v->extradata) throw std::bad_alloc();
        std::copy(first.data.begin(), first.data.end(), v->extradata);
        audio->time_base = {1, 16000};
        auto a = audio->codecpar;
        a->codec_type = AVMEDIA_TYPE_AUDIO;
        a->codec_id = AV_CODEC_ID_PCM_S16LE;
        a->sample_rate = 16000;
        a->bits_per_coded_sample = 16;
        a->block_align = 2;
        av_channel_layout_default(&a->ch_layout, 1);
        check(avio_open(&ctx->pb, path.c_str(), AVIO_FLAG_WRITE));
        av_dict_set(&options, "movflags", "+faststart", 0);
        check(avformat_write_header(ctx, &options));
        auto write = [&](const EncodedPacket& p, AVStream* stream, int64_t duration) {
            check(av_new_packet(pkt, int(p.data.size())));
            std::copy(p.data.begin(), p.data.end(), pkt->data);
            pkt->stream_index = stream->index;
            pkt->pts = pkt->dts = av_rescale_q(p.monotonic_ns - first.monotonic_ns,
                                               {1, 1000000000}, stream->time_base);
            if (stream == video && p.pts_us != p.dts_us)
                pkt->dts += av_rescale_q(p.dts_us - p.pts_us, {1, 1000000}, stream->time_base);
            pkt->duration = duration;
            if (p.is_keyframe) pkt->flags |= AV_PKT_FLAG_KEY;
            check(av_interleaved_write_frame(ctx, pkt));
        };
        size_t j = 0;
        for (auto& p : clip.video) {
            while (j < clip.audio.size() && clip.audio[j].monotonic_ns <= p.monotonic_ns) {
                write(clip.audio[j], audio, clip.audio[j].data.size()/2);
                ++j;
            }
            write(p, video, av_rescale_q(1, {1, clip.fps}, video->time_base));
        }
        for (; j < clip.audio.size(); ++j) write(clip.audio[j], audio, clip.audio[j].data.size()/2);
        check(av_write_trailer(ctx));
        check(avio_closep(&ctx->pb));
        ok = true;
    } catch (const std::exception& e) {
        if (error) *error = e.what();
    }
    av_dict_free(&options);
    av_packet_free(&pkt);
    if (ctx && ctx->pb) avio_closep(&ctx->pb);
    avformat_free_context(ctx);
    if (elapsed) *elapsed = std::chrono::duration<double, std::milli>(
        std::chrono::steady_clock::now() - start).count();
    return ok;
}
}
#endif
