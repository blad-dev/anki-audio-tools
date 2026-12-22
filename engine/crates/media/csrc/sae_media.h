// C ABI of the media shim; mirrored by src/ffi.rs.
#pragma once
#include <stdint.h>

typedef struct SaeProbe {
    int64_t duration_us;
    int32_t has_duration;
    int32_t has_audio;
    char codec[32];
    int32_t sample_rate;
    int32_t channels;
    int64_t bit_rate;
    int32_t bits_per_raw_sample;
    char sample_fmt[16];
} SaeProbe;

typedef struct SaeRenderSpec {
    const char *input;
    const char *output;
    const char *filters;      // the -filter:a chain
    const char *encoder;      // e.g. "libmp3lame"
    const char *muxer;        // NULL or "" = from the output extension; "adts" for .aac
    int64_t bit_rate;         // -b:a in bit/s; 0 = not given
    int32_t q;                // -q:a; -1 = not given
    int32_t sample_rate;      // -ar; 0 = not given
    int32_t channels;         // -ac; 0 = not given
    int32_t compression_level;// -compression_level; -1 = not given
    const volatile int32_t *cancel;
    // Not NULL: the input's bytes come from here and `input` is only its name. Returns how many it wrote (at least 1), or
    // an AVERROR (AVERROR_EOF at the end). It may wait for more.
    int (*read)(void *opaque, uint8_t *buf, int size);
    void *opaque;
    // Not NULL: gets every message of the chain's silencedetect filters, as ffmpeg prints them.
    void (*log)(void *log_opaque, const char *text);
    void *log_opaque;
} SaeRenderSpec;

typedef struct SaeRenderOut {
    int64_t samples_out;
    int32_t sample_rate;
} SaeRenderOut;

// Decoded samples of the first audio stream, as `ffmpeg -i IN -f f64le` gives them (no
// resampling, no remixing), planar: channel c is planes[c][0..frames).
typedef struct SaePcm {
    int32_t sample_rate;
    int32_t channels;
    int64_t frames;
    double **planes;
} SaePcm;

void sae_quiet_logs(void);
int sae_probe(const char *path, SaeProbe *out, char *err, int errlen);
int sae_decode(const char *path, const volatile int32_t *cancel, SaePcm *out, char *err, int errlen);
void sae_pcm_free(SaePcm *pcm);
int sae_render(const SaeRenderSpec *spec, SaeRenderOut *out, char *err, int errlen);
