// Probe and render with FFmpeg's libraries, in-process.
//
// render mirrors what the ffmpeg 8.1.1 CLI does for
//   ffmpeg -y -i IN -vn -filter:a CHAIN -codec:a ENC [-b:a B|-q:a Q] [-ar R] [-ac C] [-f MUX] OUT
// so the output is byte-identical to the original add-on's command lines (SPEC D8):
//   * demux: timestamps shifted by -start_time (fftools ts_fixup, no -copyts);
//   * decode: frame timestamps converted to 1/sample_rate (fftools audio_ts_process);
//   * filter: abuffer -> CHAIN -> aformat(encoder formats, -ar, -ac) -> abuffersink,
//     created in fftools' order (CHAIN first; negotiation depends on it), with
//     output_sample_bits=24 for 24-bit encoders and fixed-size frames for encoders
//     without variable frame size;
//   * encode: time base from the sink, bits_per_raw_sample as fftools enc_open;
//   * mux: global and stream metadata copied, stream "encoder" tag, disposition copied.
// Every entry point is reentrant; cancellation is polled through *cancel.

#include "sae_media.h"

#include <libavcodec/avcodec.h>
#include <libavcodec/version.h>
#include <libavfilter/avfilter.h>
#include <libavfilter/buffersink.h>
#include <libavfilter/buffersrc.h>
#include <libavformat/avformat.h>
#include <libavutil/avstring.h>
#include <libavutil/bprint.h>
#include <libavutil/channel_layout.h>
#include <libavutil/mathematics.h>
#include <libavutil/opt.h>
#include <libswresample/swresample.h>

#include <limits.h>
#include <stdio.h>
#include <string.h>

#define READ_BUFFER 32768

static void set_err(char *err, int errlen, const char *what, int code) {
    if (!err || errlen <= 0) return;
    if (code) {
        char buf[AV_ERROR_MAX_STRING_SIZE] = {0};
        av_strerror(code, buf, sizeof(buf));
        snprintf(err, (size_t)errlen, "%s: %s", what, buf);
    } else {
        snprintf(err, (size_t)errlen, "%s", what);
    }
}

static int interrupt_cb(void *opaque) {
    const volatile int32_t *cancel = opaque;
    return cancel && *cancel;
}

void sae_quiet_logs(void) { av_log_set_level(AV_LOG_QUIET); }

// The render that wants silencedetect's messages. Per thread, as the filter speaks on the thread that feeds the graph or
// frees it (a silence at the end); by then it does not know its graph any more.
static _Thread_local const SaeRenderSpec *listening;

static void log_callback(void *owner, int level, const char *format, va_list args) {
    if (listening && owner && level <= AV_LOG_INFO && *(const AVClass **)owner == avfilter_get_class() &&
        !strcmp(((const AVFilterContext *)owner)->filter->name, "silencedetect")) {
        char text[256];
        vsnprintf(text, sizeof(text), format, args);
        listening->log(listening->log_opaque, text);
    }
    av_log_default_callback(owner, level, format, args);
}

// `io`: where the bytes come from, or NULL for the file at `path`. It stays the caller's.
static int open_input(const char *path, AVIOContext *io, const volatile int32_t *cancel, AVFormatContext **out,
                      char *err, int errlen) {
    AVFormatContext *ic = avformat_alloc_context();
    if (!ic) return AVERROR(ENOMEM);
    ic->interrupt_callback.callback = interrupt_cb;
    ic->interrupt_callback.opaque = (void *)cancel;
    ic->pb = io;
    // A 16-bit WAV's first 32 packets (2.7 s) are held back to see whether they hide another format. One from `io` is
    // our own sound, and the encoder must start on it at once.
    if (io) ic->max_probe_packets = 1;
    int ret = avformat_open_input(&ic, path, NULL, NULL);
    if (ret < 0) {
        set_err(err, errlen, "Could not open input", ret);
        return ret;
    }
    // This reads up to 5 s of audio first. A WAV from `io` has said everything in its header, and must not wait.
    ret = io ? 0 : avformat_find_stream_info(ic, NULL);
    if (ret < 0) {
        set_err(err, errlen, "Could not read stream info", ret);
        avformat_close_input(&ic);
        return ret;
    }
    *out = ic;
    return 0;
}

static int first_audio_stream(const AVFormatContext *ic) {
    for (unsigned i = 0; i < ic->nb_streams; i++)
        if (ic->streams[i]->codecpar->codec_type == AVMEDIA_TYPE_AUDIO) return (int)i;
    return -1;
}

// How long the packets of the stream are together, in microseconds; 0 when they do not say.
static int64_t packets_us(AVFormatContext *ic, int idx) {
    AVPacket *pkt = av_packet_alloc();
    int64_t sum = 0;
    if (!pkt) return 0;
    while (av_read_frame(ic, pkt) >= 0) {
        if (pkt->stream_index == idx) sum += pkt->duration;
        av_packet_unref(pkt);
    }
    av_packet_free(&pkt);
    return av_rescale_q(sum, ic->streams[idx]->time_base, AV_TIME_BASE_Q);
}

int sae_probe(const char *path, SaeProbe *out, char *err, int errlen) {
    memset(out, 0, sizeof(*out));
    AVFormatContext *ic = NULL;
    int ret = open_input(path, NULL, NULL, &ic, err, errlen);
    if (ret < 0) return ret;
    out->duration_us = ic->duration;
    out->has_duration = ic->duration != AV_NOPTS_VALUE;
    int idx = first_audio_stream(ic);
    if (idx >= 0) {
        const AVCodecParameters *par = ic->streams[idx]->codecpar;
        out->has_audio = 1;
        const AVCodecDescriptor *desc = avcodec_descriptor_get(par->codec_id);
        av_strlcpy(out->codec, desc ? desc->name : "unknown", sizeof(out->codec));
        out->sample_rate = par->sample_rate;
        out->channels = par->ch_layout.nb_channels;
        out->bit_rate = par->bit_rate;
        out->bits_per_raw_sample = par->bits_per_raw_sample;
        const char *fmt = av_get_sample_fmt_name((enum AVSampleFormat)par->format);
        av_strlcpy(out->sample_fmt, fmt ? fmt : "", sizeof(out->sample_fmt));
        // Without a length in the file (raw AAC, some MP3s, what a browser recorded) FFmpeg guesses it from the bit rate
        // of the start, or not at all. When that is too short, every edit would cut off the clip's end.
        if (!out->has_duration || ic->duration_estimation_method == AVFMT_DURATION_FROM_BITRATE) {
            int64_t counted = packets_us(ic, idx);
            if (counted > 0 && (!out->has_duration || counted > out->duration_us)) {
                out->duration_us = counted;
                out->has_duration = 1;
            }
        }
    }
    avformat_close_input(&ic);
    return 0;
}

// ---- one format for the whole clip ---------------------------------------------------

// A clip put together of several can change its channels, rate or sample format on the way. What follows is brought
// into the format of its first frame, as the ffmpeg CLI goes on after such a change.
typedef struct Uniform {
    AVFrame *first;  // without samples: the format
    AVFrame *made;
    SwrContext *swr;
    AVFrame *from;  // the format `swr` takes, without samples
} Uniform;

static void uniform_free(Uniform *u) {
    av_frame_free(&u->first);
    av_frame_free(&u->made);
    av_frame_free(&u->from);
    swr_free(&u->swr);
}

static int same_format(const AVFrame *a, const AVFrame *b) {
    return a->format == b->format && a->sample_rate == b->sample_rate &&
           a->ch_layout.nb_channels == b->ch_layout.nb_channels;
}

static int keep_format(AVFrame **kept, const AVFrame *f) {
    av_frame_free(kept);
    if (!(*kept = av_frame_alloc())) return AVERROR(ENOMEM);
    (*kept)->format = f->format;
    (*kept)->sample_rate = f->sample_rate;
    int ret = av_channel_layout_copy(&(*kept)->ch_layout, &f->ch_layout);
    if (ret >= 0 && f->ch_layout.order == AV_CHANNEL_ORDER_UNSPEC)
        av_channel_layout_default(&(*kept)->ch_layout, f->ch_layout.nb_channels);
    return ret;
}

// `frame`, or the same sound in the first frame's format; `*frame` stays the caller's either way.
static int uniform(Uniform *u, AVFrame **frame) {
    AVFrame *f = *frame;
    int ret;
    if (!u->first) return keep_format(&u->first, f);
    if (same_format(u->first, f)) return 0;
    if (!u->from || !same_format(u->from, f)) {
        swr_free(&u->swr);
        if ((ret = keep_format(&u->from, f)) < 0) return ret;
        ret = swr_alloc_set_opts2(&u->swr, &u->first->ch_layout, u->first->format, u->first->sample_rate,
                                  &u->from->ch_layout, u->from->format, u->from->sample_rate, 0, NULL);
        if (ret >= 0) ret = swr_init(u->swr);
        if (ret < 0) {
            av_frame_free(&u->from);
            return ret;
        }
    }
    av_frame_free(&u->made);
    if ((ret = keep_format(&u->made, u->first)) < 0) return ret;
    AVFrame *made = u->made;
    if ((made->nb_samples = swr_get_out_samples(u->swr, f->nb_samples)) <= 0) return AVERROR(EINVAL);
    if ((ret = av_frame_get_buffer(made, 0)) < 0) return ret;
    if (f->pts != AV_NOPTS_VALUE && f->time_base.num == 1 && f->time_base.den == f->sample_rate) {
        made->time_base = (AVRational){1, made->sample_rate};
        // as aresample: without gaps, although the counts of samples are rounded
        made->pts = av_rescale(swr_next_pts(u->swr, f->pts * made->sample_rate), 1, f->sample_rate);
    }
    ret = swr_convert(u->swr, made->extended_data, made->nb_samples, (const uint8_t **)f->extended_data, f->nb_samples);
    if (ret < 0) return ret;
    made->nb_samples = made->duration = ret;
    *frame = made;
    return 0;
}

// ---- decode to PCM -------------------------------------------------------------------

void sae_pcm_free(SaePcm *pcm) {
    if (pcm->planes)
        for (int c = 0; c < pcm->channels; c++) av_freep(&pcm->planes[c]);
    av_freep(&pcm->planes);
    memset(pcm, 0, sizeof(*pcm));
}

// One sample as a double: integers scaled to [-1, 1) as FFmpeg's own s16/s32 -> dbl conversion.
static double sample_at(const AVFrame *f, enum AVSampleFormat fmt, int channel, int index) {
    int planar = av_sample_fmt_is_planar(fmt);
    int at = planar ? index : index * f->ch_layout.nb_channels + channel;
    const uint8_t *data = f->extended_data[planar ? channel : 0];
    switch (av_get_packed_sample_fmt(fmt)) {
    case AV_SAMPLE_FMT_U8: return (data[at] - 0x80) * (1.0 / (1 << 7));
    case AV_SAMPLE_FMT_S16: return ((const int16_t *)data)[at] * (1.0 / (1 << 15));
    case AV_SAMPLE_FMT_S32: return ((const int32_t *)data)[at] * (1.0 / (1U << 31));
    case AV_SAMPLE_FMT_S64: return ((const int64_t *)data)[at] * (1.0 / 9223372036854775808.0);
    case AV_SAMPLE_FMT_FLT: return ((const float *)data)[at];
    case AV_SAMPLE_FMT_DBL: return ((const double *)data)[at];
    default: return 0.0;
    }
}

static int append_frame(SaePcm *out, int64_t *capacity, const AVFrame *f, char *err, int errlen) {
    enum AVSampleFormat fmt = (enum AVSampleFormat)f->format;
    enum AVSampleFormat packed = av_get_packed_sample_fmt(fmt);
    if (packed != AV_SAMPLE_FMT_U8 && packed != AV_SAMPLE_FMT_S16 && packed != AV_SAMPLE_FMT_S32 &&
        packed != AV_SAMPLE_FMT_S64 && packed != AV_SAMPLE_FMT_FLT && packed != AV_SAMPLE_FMT_DBL) {
        set_err(err, errlen, "Unsupported sample format", 0);
        return AVERROR_PATCHWELCOME;
    }
    if (!out->planes) {
        out->channels = f->ch_layout.nb_channels;
        out->sample_rate = f->sample_rate;
        if (out->channels <= 0 || out->sample_rate <= 0) {
            set_err(err, errlen, "The audio stream has no channels or sample rate", 0);
            return AVERROR_INVALIDDATA;
        }
        out->planes = av_calloc(out->channels, sizeof(*out->planes));
        if (!out->planes) return AVERROR(ENOMEM);
    }
    if (out->frames + f->nb_samples > *capacity) {
        int64_t grown = FFMAX(out->frames + f->nb_samples, *capacity * 2);
        if (grown > INT64_MAX / (int64_t)sizeof(double) || (uint64_t)grown * sizeof(double) > SIZE_MAX)
            return AVERROR(ENOMEM);
        for (int c = 0; c < out->channels; c++) {
            double *plane = av_realloc(out->planes[c], (size_t)grown * sizeof(double));
            if (!plane) return AVERROR(ENOMEM);
            out->planes[c] = plane;
        }
        *capacity = grown;
    }
    for (int c = 0; c < out->channels; c++)
        for (int i = 0; i < f->nb_samples; i++) out->planes[c][out->frames + i] = sample_at(f, fmt, c, i);
    out->frames += f->nb_samples;
    return 0;
}

static int decode_into(AVCodecContext *dec, const AVPacket *pkt, AVFrame *frame, Uniform *format, SaePcm *out, int64_t *capacity,
                       const volatile int32_t *cancel, char *err, int errlen) {
    int ret = avcodec_send_packet(dec, pkt);
    if (ret < 0 && ret != AVERROR_EOF && ret != AVERROR_INVALIDDATA) return ret;
    for (;;) {
        if (cancel && *cancel) return AVERROR_EXIT;
        ret = avcodec_receive_frame(dec, frame);
        if (ret == AVERROR(EAGAIN) || ret == AVERROR_EOF) return 0;
        if (ret < 0) continue;  // as ffmpeg: a damaged frame is skipped
        AVFrame *even = frame;
        ret = uniform(format, &even);
        if (ret >= 0) ret = append_frame(out, capacity, even, err, errlen);
        av_frame_unref(frame);
        if (ret < 0) return ret;
    }
}

int sae_decode(const char *path, const volatile int32_t *cancel, SaePcm *out, char *err, int errlen) {
    memset(out, 0, sizeof(*out));
    AVFormatContext *ic = NULL;
    AVCodecContext *dec = NULL;
    AVPacket *pkt = av_packet_alloc();
    AVFrame *frame = av_frame_alloc();
    int64_t capacity = 0;
    Uniform format = {0};
    int ret = (!pkt || !frame) ? AVERROR(ENOMEM) : open_input(path, NULL, cancel, &ic, err, errlen);
    if (ret < 0) goto done;
    int idx = av_find_best_stream(ic, AVMEDIA_TYPE_AUDIO, -1, -1, NULL, 0);
    if (idx < 0) {
        set_err(err, errlen, "The input has no audio stream", 0);
        ret = idx;
        goto done;
    }
    for (unsigned i = 0; i < ic->nb_streams; i++)
        if ((int)i != idx) ic->streams[i]->discard = AVDISCARD_ALL;
    const AVCodec *codec = avcodec_find_decoder(ic->streams[idx]->codecpar->codec_id);
    if (!codec) {
        set_err(err, errlen, "No decoder for the audio stream", 0);
        ret = AVERROR_DECODER_NOT_FOUND;
        goto done;
    }
    dec = avcodec_alloc_context3(codec);
    if (!dec) {
        ret = AVERROR(ENOMEM);
        goto done;
    }
    if ((ret = avcodec_parameters_to_context(dec, ic->streams[idx]->codecpar)) < 0) goto done;
    dec->pkt_timebase = ic->streams[idx]->time_base;
    if ((ret = avcodec_open2(dec, codec, NULL)) < 0) {
        set_err(err, errlen, "Could not open the decoder", ret);
        goto done;
    }
    for (;;) {
        if (cancel && *cancel) {
            ret = AVERROR_EXIT;
            goto done;
        }
        ret = av_read_frame(ic, pkt);
        if (ret == AVERROR_EOF) break;
        if (ret < 0) {
            if (cancel && *cancel) ret = AVERROR_EXIT;
            else set_err(err, errlen, "Could not read the input", ret);
            goto done;
        }
        if (pkt->stream_index == idx) ret = decode_into(dec, pkt, frame, &format, out, &capacity, cancel, err, errlen);
        av_packet_unref(pkt);
        if (ret < 0) goto done;
    }
    ret = decode_into(dec, NULL, frame, &format, out, &capacity, cancel, err, errlen);
    if (ret >= 0 && !out->planes) {
        set_err(err, errlen, "The audio stream has no samples", 0);
        ret = AVERROR_INVALIDDATA;
    }

done:
    if (ret == AVERROR_EXIT) set_err(err, errlen, "cancelled", 0);
    else if (ret < 0 && err && !err[0]) set_err(err, errlen, "Could not decode the audio", ret);
    if (ret < 0) sae_pcm_free(out);
    uniform_free(&format);
    avcodec_free_context(&dec);
    av_frame_free(&frame);
    av_packet_free(&pkt);
    avformat_close_input(&ic);
    return ret < 0 ? ret : 0;
}

// ---- render ------------------------------------------------------------------------

typedef struct Render {
    const SaeRenderSpec *spec;
    AVFormatContext *ic, *oc;
    int in_idx;
    AVCodecContext *dec, *enc;
    AVFilterGraph *graph;
    AVFilterContext *src, *sink;
    AVStream *ost;
    AVPacket *pkt;
    AVFrame *frame, *filt;
    // fftools audio_ts_process state
    AVRational last_frame_tb;
    int last_frame_sample_rate;
    int64_t last_frame_pts, last_frame_duration_est, last_filter_in_rescale_delta;
    int64_t ts_offset;
    int64_t samples_out;
    Uniform format;
    AVIOContext *io;     // spec->read's
    int64_t last_dts;  // of the packets written
    int filters_done;  // the filters take no more input
    int dec_bits_per_raw_sample;
} Render;

static AVRational audio_samplerate_update(Render *r, const AVFrame *frame) {
    const int prev = r->last_frame_tb.den;
    const int sr = frame->sample_rate;
    if (frame->sample_rate == r->last_frame_sample_rate) return r->last_frame_tb;
    int64_t gcd = av_gcd(prev, sr);
    AVRational tb_new;
    if (prev / gcd >= INT_MAX / sr)
        tb_new = (AVRational){1, 28224000};
    else
        tb_new = (AVRational){1, (int)(prev / gcd * sr)};
    if (frame->time_base.num == 1 && frame->time_base.den > tb_new.den &&
        !(frame->time_base.den % tb_new.den))
        tb_new = frame->time_base;
    if (r->last_frame_pts != AV_NOPTS_VALUE)
        r->last_frame_pts = av_rescale_q(r->last_frame_pts, r->last_frame_tb, tb_new);
    r->last_frame_duration_est = av_rescale_q(r->last_frame_duration_est, r->last_frame_tb, tb_new);
    r->last_frame_tb = tb_new;
    r->last_frame_sample_rate = frame->sample_rate;
    return r->last_frame_tb;
}

static void audio_ts_process(Render *r, AVFrame *frame) {
    AVRational tb_filter = (AVRational){1, frame->sample_rate};
    AVRational tb = audio_samplerate_update(r, frame);
    int64_t pts_pred = r->last_frame_pts == AV_NOPTS_VALUE ? 0
                                                           : r->last_frame_pts + r->last_frame_duration_est;
    if (frame->pts == AV_NOPTS_VALUE) {
        frame->pts = pts_pred;
        frame->time_base = tb;
    } else if (r->last_frame_pts != AV_NOPTS_VALUE &&
               frame->pts > av_rescale_q_rnd(pts_pred, tb, frame->time_base, AV_ROUND_UP)) {
        r->last_filter_in_rescale_delta = AV_NOPTS_VALUE;
    }
    frame->pts = av_rescale_delta(frame->time_base, frame->pts, tb, frame->nb_samples,
                                  &r->last_filter_in_rescale_delta, tb);
    r->last_frame_pts = frame->pts;
    r->last_frame_duration_est = av_rescale_q(frame->nb_samples, tb_filter, tb);
    frame->pts = av_rescale_q(frame->pts, tb, tb_filter);
    frame->duration = frame->nb_samples;
    frame->time_base = tb_filter;
}

static int open_decoder(Render *r, char *err, int errlen) {
    AVStream *st = r->ic->streams[r->in_idx];
    const AVCodec *codec = avcodec_find_decoder(st->codecpar->codec_id);
    if (!codec) {
        set_err(err, errlen, "No decoder for the audio stream", 0);
        return AVERROR_DECODER_NOT_FOUND;
    }
    // The usual layout for a source that names none, as ffmpeg's guess_input_channel_layout().
    AVChannelLayout *layout = &st->codecpar->ch_layout;
    if (layout->order == AV_CHANNEL_ORDER_UNSPEC) av_channel_layout_default(layout, layout->nb_channels);
    r->dec = avcodec_alloc_context3(codec);
    if (!r->dec) return AVERROR(ENOMEM);
    int ret = avcodec_parameters_to_context(r->dec, st->codecpar);
    if (ret < 0) return ret;
    r->dec->pkt_timebase = st->time_base;
    r->dec->flags |= AV_CODEC_FLAG_COPY_OPAQUE;
    AVDictionary *opts = NULL;
    av_dict_set(&opts, "threads", "auto", 0);
    ret = avcodec_open2(r->dec, codec, &opts);
    av_dict_free(&opts);
    if (ret < 0) set_err(err, errlen, "Could not open the decoder", ret);
    return ret;
}

static int build_graph(Render *r, const AVFrame *first, const AVCodec *enc_codec, char *err, int errlen) {
    const SaeRenderSpec *s = r->spec;
    AVBPrint bp;
    int ret;

    r->graph = avfilter_graph_alloc();
    if (!r->graph) return AVERROR(ENOMEM);
    // fftools leaves "threads" at auto (0): one per core, started for every graph (~2 ms). None of the filters we use
    // can share its work between them, so one thread gives the same sound.
    av_opt_set_int(r->graph, "threads", 1, 0);
    // fftools: 24-bit encoders (pcm_s24le) get output_sample_bits=24 in the swr options.
    if (av_get_exact_bits_per_sample(enc_codec->id) == 24)
        av_opt_set(r->graph, "aresample_swr_opts", "output_sample_bits=24", 0);

    // Filters are created in fftools' order, because format negotiation visits them in that
    // order: the parsed chain, then the input buffer, then the sink and its aformat.
    AVFilterGraphSegment *seg = NULL;
    AVFilterInOut *inputs = NULL, *outputs = NULL;
    ret = avfilter_graph_segment_parse(r->graph, s->filters, 0, &seg);
    if (ret >= 0) ret = avfilter_graph_segment_create_filters(seg, 0);
    if (ret >= 0) ret = avfilter_graph_segment_apply(seg, 0, &inputs, &outputs);
    avfilter_graph_segment_free(&seg);
    if (ret >= 0 && (!inputs || inputs->next || !outputs || outputs->next)) ret = AVERROR(EINVAL);
    if (ret < 0) {
        avfilter_inout_free(&inputs);
        avfilter_inout_free(&outputs);
        set_err(err, errlen, "Could not parse the filter chain", ret);
        return ret;
    }

    av_bprint_init(&bp, 0, AV_BPRINT_SIZE_AUTOMATIC);
    av_bprintf(&bp, "time_base=%d/%d:sample_rate=%d:sample_fmt=%s", first->time_base.num,
               first->time_base.den, first->sample_rate,
               av_get_sample_fmt_name((enum AVSampleFormat)first->format));
    if (av_channel_layout_check(&first->ch_layout) && first->ch_layout.order != AV_CHANNEL_ORDER_UNSPEC) {
        av_bprintf(&bp, ":channel_layout=");
        av_channel_layout_describe_bprint(&first->ch_layout, &bp);
    } else {
        av_bprintf(&bp, ":channels=%d", first->ch_layout.nb_channels);
    }
    ret = avfilter_graph_create_filter(&r->src, avfilter_get_by_name("abuffer"), "graph_0_in_0_0",
                                       bp.str, NULL, r->graph);
    av_bprint_finalize(&bp, NULL);
    if (ret >= 0) ret = avfilter_link(r->src, 0, inputs->filter_ctx, inputs->pad_idx);
    avfilter_inout_free(&inputs);
    if (ret < 0) {
        avfilter_inout_free(&outputs);
        set_err(err, errlen, "Could not create the filter input", ret);
        return ret;
    }
    AVFilterContext *last = outputs->filter_ctx;
    int last_pad = outputs->pad_idx;
    avfilter_inout_free(&outputs);

    ret = avfilter_graph_create_filter(&r->sink, avfilter_get_by_name("abuffersink"), "out_0_0", NULL,
                                       NULL, r->graph);
    if (ret < 0) return ret;

    // aformat with the encoder's formats, -ar and -ac (fftools choose_* helpers).
    av_bprint_init(&bp, 0, AV_BPRINT_SIZE_AUTOMATIC);
    const enum AVSampleFormat *fmts = NULL;
    avcodec_get_supported_config(NULL, enc_codec, AV_CODEC_CONFIG_SAMPLE_FORMAT, 0, (const void **)&fmts, NULL);
    if (fmts) {
        av_bprintf(&bp, "sample_fmts=");
        for (const enum AVSampleFormat *p = fmts; *p != AV_SAMPLE_FMT_NONE; p++)
            av_bprintf(&bp, "%s|", av_get_sample_fmt_name(*p));
        bp.str[--bp.len] = '\0';
        av_bprint_chars(&bp, ':', 1);
    }
    if (s->sample_rate > 0) {
        av_bprintf(&bp, "sample_rates=%d:", s->sample_rate);
    } else {
        const int *rates = NULL;
        avcodec_get_supported_config(NULL, enc_codec, AV_CODEC_CONFIG_SAMPLE_RATE, 0, (const void **)&rates, NULL);
        if (rates) {
            av_bprintf(&bp, "sample_rates=");
            for (const int *p = rates; *p; p++) av_bprintf(&bp, "%d|", *p);
            bp.str[--bp.len] = '\0';
            av_bprint_chars(&bp, ':', 1);
        }
    }
    if (s->channels > 0) {
        AVChannelLayout layout;
        av_channel_layout_default(&layout, s->channels);
        av_bprintf(&bp, "channel_layouts=");
        av_channel_layout_describe_bprint(&layout, &bp);
        av_bprint_chars(&bp, ':', 1);
        av_channel_layout_uninit(&layout);
    } else {
        const AVChannelLayout *layouts = NULL;
        avcodec_get_supported_config(NULL, enc_codec, AV_CODEC_CONFIG_CHANNEL_LAYOUT, 0, (const void **)&layouts, NULL);
        if (layouts) {
            av_bprintf(&bp, "channel_layouts=");
            for (const AVChannelLayout *p = layouts; p->nb_channels; p++) {
                av_channel_layout_describe_bprint(p, &bp);
                av_bprintf(&bp, "|");
            }
            bp.str[--bp.len] = '\0';
            av_bprint_chars(&bp, ':', 1);
        }
    }
    if (bp.len) {
        AVFilterContext *format = NULL;
        ret = avfilter_graph_create_filter(&format, avfilter_get_by_name("aformat"), "format_out_0_0", bp.str,
                                           NULL, r->graph);
        if (ret >= 0) ret = avfilter_link(last, last_pad, format, 0);
        if (ret < 0) {
            av_bprint_finalize(&bp, NULL);
            set_err(err, errlen, "Could not create the output format filter", ret);
            return ret;
        }
        last = format;
        last_pad = 0;
    }
    av_bprint_finalize(&bp, NULL);
    if ((ret = avfilter_link(last, last_pad, r->sink, 0)) < 0) return ret;
    ret = avfilter_graph_config(r->graph, NULL);
    if (ret < 0) set_err(err, errlen, "Could not configure the filter graph", ret);
    return ret;
}

static int open_encoder_and_muxer(Render *r, const AVCodec *codec, char *err, int errlen) {
    const SaeRenderSpec *s = r->spec;
    int ret = avformat_alloc_output_context2(&r->oc, NULL, s->muxer && *s->muxer ? s->muxer : NULL, s->output);
    if (ret < 0 || !r->oc) {
        set_err(err, errlen, "Could not choose an output format", ret);
        return ret < 0 ? ret : AVERROR(EINVAL);
    }
    r->oc->interrupt_callback.callback = interrupt_cb;
    r->oc->interrupt_callback.opaque = (void *)s->cancel;

    r->enc = avcodec_alloc_context3(codec);
    if (!r->enc) return AVERROR(ENOMEM);
    r->enc->sample_fmt = (enum AVSampleFormat)av_buffersink_get_format(r->sink);
    r->enc->sample_rate = av_buffersink_get_sample_rate(r->sink);
    ret = av_buffersink_get_ch_layout(r->sink, &r->enc->ch_layout);
    if (ret < 0) return ret;
    r->enc->time_base = av_buffersink_get_time_base(r->sink);
    int bytes_bits = av_get_bytes_per_sample(r->enc->sample_fmt) << 3;
    r->enc->bits_per_raw_sample = FFMIN(r->dec_bits_per_raw_sample, bytes_bits);
    if (s->bit_rate > 0) r->enc->bit_rate = s->bit_rate;
    if (s->q >= 0) {
        r->enc->flags |= AV_CODEC_FLAG_QSCALE;
        r->enc->global_quality = FF_QP2LAMBDA * s->q;
    }
    if (s->compression_level >= 0) r->enc->compression_level = s->compression_level;
    if (r->oc->oformat->flags & AVFMT_GLOBALHEADER) r->enc->flags |= AV_CODEC_FLAG_GLOBAL_HEADER;
    if (codec->capabilities & AV_CODEC_CAP_ENCODER_REORDERED_OPAQUE) r->enc->flags |= AV_CODEC_FLAG_COPY_OPAQUE;
    r->enc->flags |= AV_CODEC_FLAG_FRAME_DURATION;

    AVDictionary *opts = NULL;
    av_dict_set(&opts, "threads", "auto", 0);
    ret = avcodec_open2(r->enc, codec, &opts);
    av_dict_free(&opts);
    if (ret < 0) {
        set_err(err, errlen, "Could not open the encoder", ret);
        return ret;
    }
    if (!(codec->capabilities & AV_CODEC_CAP_VARIABLE_FRAME_SIZE) && r->enc->frame_size > 0)
        av_buffersink_set_frame_size(r->sink, (unsigned)r->enc->frame_size);

    r->ost = avformat_new_stream(r->oc, NULL);
    if (!r->ost) return AVERROR(ENOMEM);
    ret = avcodec_parameters_from_context(r->ost->codecpar, r->enc);
    if (ret < 0) return ret;
    r->ost->time_base = r->enc->time_base;

    // Metadata as fftools: encoder id, then the input's global and stream metadata.
    AVStream *ist = r->ic->streams[r->in_idx];
    char encoder[256];
    snprintf(encoder, sizeof(encoder), "%s %s", LIBAVCODEC_IDENT, codec->name);
    av_dict_set(&r->ost->metadata, "encoder", encoder, AV_DICT_DONT_OVERWRITE);
    av_dict_copy(&r->oc->metadata, r->ic->metadata, AV_DICT_DONT_OVERWRITE);
    av_dict_set(&r->oc->metadata, "creation_time", NULL, 0);
    av_dict_set(&r->oc->metadata, "company_name", NULL, 0);
    av_dict_set(&r->oc->metadata, "product_name", NULL, 0);
    av_dict_set(&r->oc->metadata, "product_version", NULL, 0);
    av_dict_copy(&r->ost->metadata, ist->metadata, AV_DICT_DONT_OVERWRITE);
    r->ost->disposition = ist->disposition;

    // Chapters as fftools copy_chapters (no recording time limits here).
    for (unsigned i = 0; i < r->ic->nb_chapters; i++) {
        AVChapter *in_ch = r->ic->chapters[i];
        int64_t ts_off = av_rescale_q(-r->ts_offset, AV_TIME_BASE_Q, in_ch->time_base);
        AVChapter *out_ch = av_mallocz(sizeof(*out_ch));
        if (!out_ch) return AVERROR(ENOMEM);
        out_ch->id = in_ch->id;
        out_ch->time_base = in_ch->time_base;
        out_ch->start = FFMAX(0, in_ch->start - ts_off);
        out_ch->end = in_ch->end - ts_off;
        av_dict_copy(&out_ch->metadata, in_ch->metadata, 0);
        AVChapter **list = av_realloc_array(r->oc->chapters, r->oc->nb_chapters + 1, sizeof(*list));
        if (!list) {
            av_dict_free(&out_ch->metadata);
            av_free(out_ch);
            return AVERROR(ENOMEM);
        }
        r->oc->chapters = list;
        r->oc->chapters[r->oc->nb_chapters++] = out_ch;
    }

    if (!(r->oc->oformat->flags & AVFMT_NOFILE)) {
        ret = avio_open2(&r->oc->pb, s->output, AVIO_FLAG_WRITE, &r->oc->interrupt_callback, NULL);
        if (ret < 0) {
            set_err(err, errlen, "Could not open the output file", ret);
            return ret;
        }
    }
    ret = avformat_write_header(r->oc, NULL);
    if (ret < 0) set_err(err, errlen, "Could not write the output header", ret);
    return ret;
}

// A damaged source can go back in time, which muxers refuse: such a packet follows the last one (fftools
// mux_fixup_ts).
static void repair_ts(Render *r) {
    AVPacket *pkt = r->pkt;
    if (pkt->dts != AV_NOPTS_VALUE && r->last_dts != AV_NOPTS_VALUE) {
        int64_t next = r->last_dts + !(r->oc->oformat->flags & AVFMT_TS_NONSTRICT);
        if (pkt->dts < next) {
            if (pkt->pts >= pkt->dts) pkt->pts = FFMAX(pkt->pts, next);
            pkt->dts = next;
        }
    }
    r->last_dts = pkt->dts;
}

static int write_packets(Render *r) {
    int ret;
    while ((ret = avcodec_receive_packet(r->enc, r->pkt)) >= 0) {
        r->pkt->stream_index = r->ost->index;
        av_packet_rescale_ts(r->pkt, r->enc->time_base, r->ost->time_base);
        repair_ts(r);
        ret = av_interleaved_write_frame(r->oc, r->pkt);
        if (ret < 0) return ret;
    }
    return ret == AVERROR(EAGAIN) || ret == AVERROR_EOF ? 0 : ret;
}

static int drain_sink(Render *r, int flush) {
    int ret;
    for (;;) {
        ret = av_buffersink_get_frame(r->sink, r->filt);
        if (ret == AVERROR(EAGAIN)) return 0;
        if (ret == AVERROR_EOF) break;
        if (ret < 0) return ret;
        r->samples_out += r->filt->nb_samples;
        r->filt->time_base = av_buffersink_get_time_base(r->sink);
        ret = avcodec_send_frame(r->enc, r->filt);
        av_frame_unref(r->filt);
        if (ret < 0) return ret;
        if ((ret = write_packets(r)) < 0) return ret;
    }
    if (flush) {
        ret = avcodec_send_frame(r->enc, NULL);
        if (ret < 0 && ret != AVERROR_EOF) return ret;
        return write_packets(r);
    }
    return 0;
}

// Sends one decoded frame (or NULL to flush) through the graph, building it on the first frame.
static int filter_frame(Render *r, AVFrame *frame, const AVCodec *enc_codec, char *err, int errlen) {
    int ret;
    if (frame && !r->graph) {
        if ((ret = build_graph(r, frame, enc_codec, err, errlen)) < 0) return ret;
        if ((ret = open_encoder_and_muxer(r, enc_codec, err, errlen)) < 0) return ret;
    }
    if (!r->graph) {
        set_err(err, errlen, "The input has no decodable audio", 0);
        return AVERROR_INVALIDDATA;
    }
    ret = av_buffersrc_add_frame_flags(r->src, frame, AV_BUFFERSRC_FLAG_PUSH);
    // An atrim with an end needs nothing after it: the rest of the input is not read.
    if (ret == AVERROR_EOF) r->filters_done = 1;
    else if (ret < 0) return ret;
    return drain_sink(r, frame == NULL);
}

static int decode_packet(Render *r, const AVPacket *pkt, const AVCodec *enc_codec, char *err, int errlen) {
    int ret = avcodec_send_packet(r->dec, pkt);
    if (ret < 0 && ret != AVERROR_EOF && ret != AVERROR_INVALIDDATA) return ret;
    for (;;) {
        if (r->spec->cancel && *r->spec->cancel) return AVERROR_EXIT;
        ret = avcodec_receive_frame(r->dec, r->frame);
        if (ret == AVERROR(EAGAIN) || ret == AVERROR_EOF) return 0;
        if (ret < 0) continue;  // fftools logs decoding errors and goes on
        r->dec_bits_per_raw_sample = r->dec->bits_per_raw_sample;
        r->frame->time_base = r->dec->pkt_timebase;
        audio_ts_process(r, r->frame);
        AVFrame *even = r->frame;
        ret = uniform(&r->format, &even);
        if (ret >= 0) ret = filter_frame(r, even, enc_codec, err, errlen);
        av_frame_unref(r->frame);
        if (ret < 0) return ret;
        if (r->filters_done) return 0;
    }
}

int sae_render(const SaeRenderSpec *spec, SaeRenderOut *out, char *err, int errlen) {
    Render r = {0};
    int ret;
    r.spec = spec;
    r.last_frame_tb = (AVRational){1, 1};
    r.last_dts = AV_NOPTS_VALUE;
    r.last_frame_pts = AV_NOPTS_VALUE;
    r.last_filter_in_rescale_delta = AV_NOPTS_VALUE;
    memset(out, 0, sizeof(*out));

    const AVCodec *enc_codec = avcodec_find_encoder_by_name(spec->encoder);
    if (!enc_codec) {
        set_err(err, errlen, "Unknown encoder", 0);
        return AVERROR_ENCODER_NOT_FOUND;
    }
    if (spec->log) {
        listening = spec;
        av_log_set_callback(log_callback);
    }
    if (spec->read) {
        uint8_t *buf = av_malloc(READ_BUFFER);
        if (buf) r.io = avio_alloc_context(buf, READ_BUFFER, 0, spec->opaque, spec->read, NULL, NULL);
        if (!r.io) {
            av_free(buf);
            ret = AVERROR(ENOMEM);
            goto done;
        }
    }
    if ((ret = open_input(spec->input, r.io, spec->cancel, &r.ic, err, errlen)) < 0) goto done;
    r.in_idx = av_find_best_stream(r.ic, AVMEDIA_TYPE_AUDIO, -1, -1, NULL, 0);
    if (r.in_idx < 0) {
        set_err(err, errlen, "The input has no audio stream", 0);
        ret = r.in_idx;
        goto done;
    }
    for (unsigned i = 0; i < r.ic->nb_streams; i++)
        if ((int)i != r.in_idx) r.ic->streams[i]->discard = AVDISCARD_ALL;
    r.ts_offset = r.ic->start_time != AV_NOPTS_VALUE ? -r.ic->start_time : 0;
    if ((ret = open_decoder(&r, err, errlen)) < 0) goto done;
    r.pkt = av_packet_alloc();
    r.frame = av_frame_alloc();
    r.filt = av_frame_alloc();
    if (!r.pkt || !r.frame || !r.filt) {
        ret = AVERROR(ENOMEM);
        goto done;
    }

    AVStream *ist = r.ic->streams[r.in_idx];
    for (;;) {
        if (spec->cancel && *spec->cancel) {
            ret = AVERROR_EXIT;
            goto done;
        }
        ret = av_read_frame(r.ic, r.pkt);
        if (ret == AVERROR_EOF) break;
        if (ret < 0) {
            if (spec->cancel && *spec->cancel) ret = AVERROR_EXIT;
            else set_err(err, errlen, "Could not read the input", ret);
            goto done;
        }
        if (r.pkt->stream_index != r.in_idx) {
            av_packet_unref(r.pkt);
            continue;
        }
        int64_t off = av_rescale_q(r.ts_offset, AV_TIME_BASE_Q, ist->time_base);
        if (r.pkt->dts != AV_NOPTS_VALUE) r.pkt->dts += off;
        if (r.pkt->pts != AV_NOPTS_VALUE) r.pkt->pts += off;
        ret = decode_packet(&r, r.pkt, enc_codec, err, errlen);
        av_packet_unref(r.pkt);
        if (ret < 0) goto done;
        if (r.filters_done) break;
    }
    if (!r.filters_done && (ret = decode_packet(&r, NULL, enc_codec, err, errlen)) < 0) goto done;
    if ((ret = filter_frame(&r, NULL, enc_codec, err, errlen)) < 0) goto done;
    ret = av_write_trailer(r.oc);
    if (ret < 0) set_err(err, errlen, "Could not finish the output file", ret);
    out->samples_out = r.samples_out;
    out->sample_rate = r.enc ? r.enc->sample_rate : 0;

done:
    if (ret == AVERROR_EXIT) set_err(err, errlen, "cancelled", 0);
    else if (ret < 0 && err && !err[0]) set_err(err, errlen, "Audio processing failed", ret);
    if (r.oc) {
        if (r.oc->pb && !(r.oc->oformat->flags & AVFMT_NOFILE)) avio_closep(&r.oc->pb);
        avformat_free_context(r.oc);
    }
    avfilter_graph_free(&r.graph);
    listening = NULL;
    uniform_free(&r.format);
    avcodec_free_context(&r.enc);
    avcodec_free_context(&r.dec);
    av_frame_free(&r.frame);
    av_frame_free(&r.filt);
    av_packet_free(&r.pkt);
    avformat_close_input(&r.ic);
    if (r.io) av_freep(&r.io->buffer);
    avio_context_free(&r.io);
    return ret;
}
