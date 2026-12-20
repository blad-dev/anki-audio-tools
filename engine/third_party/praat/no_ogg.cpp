// Stand-ins for the Ogg/Vorbis/Opus functions Praat's Sound_extensions.cpp calls, so Praat's own
// copies of those libraries stay out of the engine (see CMakeLists.txt). The engine never asks
// Praat to read Ogg: FFmpeg decodes it. Every stand-in reports failure, so Praat's Ogg readers
// would raise "cannot open" instead of reading.
#include "vorbis_codec.h"
#include "vorbisfile.h"
#include "opusfile.h"

int ogg_page_eos(const ogg_page *) { return 1; }
int ogg_page_serialno(const ogg_page *) { return 0; }
int ogg_stream_clear(ogg_stream_state *) { return 0; }
int ogg_stream_init(ogg_stream_state *, int) { return -1; }
int ogg_stream_packetout(ogg_stream_state *, ogg_packet *) { return -1; }
int ogg_stream_pagein(ogg_stream_state *, ogg_page *) { return -1; }
char *ogg_sync_buffer(ogg_sync_state *, long) { return nullptr; }
int ogg_sync_clear(ogg_sync_state *) { return 0; }
int ogg_sync_init(ogg_sync_state *) { return -1; }
int ogg_sync_pageout(ogg_sync_state *, ogg_page *) { return -1; }
int ogg_sync_wrote(ogg_sync_state *, long) { return -1; }

const OpusHead *op_head(const OggOpusFile *, int) { return nullptr; }
OggOpusFile *op_open_file(const char *, int *error) {
	if (error) *error = OP_EFAULT;
	return nullptr;
}
ogg_int64_t op_pcm_total(const OggOpusFile *, int) { return OP_EINVAL; }
int op_read_float(OggOpusFile *, float *, int, int *) { return OP_EFAULT; }

int ov_clear(OggVorbis_File *) { return 0; }
vorbis_info *ov_info(OggVorbis_File *, int) { return nullptr; }
int ov_open_callbacks(void *, OggVorbis_File *, const char *, long, ov_callbacks) { return OV_EREAD; }
ogg_int64_t ov_pcm_total(OggVorbis_File *, int) { return OV_EINVAL; }

int vorbis_block_clear(vorbis_block *) { return 0; }
int vorbis_block_init(vorbis_dsp_state *, vorbis_block *) { return -1; }
void vorbis_comment_clear(vorbis_comment *) {}
void vorbis_comment_init(vorbis_comment *) {}
void vorbis_dsp_clear(vorbis_dsp_state *) {}
void vorbis_info_clear(vorbis_info *) {}
void vorbis_info_init(vorbis_info *) {}
int vorbis_synthesis_blockin(vorbis_dsp_state *, vorbis_block *) { return OV_EINVAL; }
int vorbis_synthesis_headerin(vorbis_info *, vorbis_comment *, ogg_packet *) { return OV_ENOTVORBIS; }
int vorbis_synthesis_init(vorbis_dsp_state *, vorbis_info *) { return -1; }
int vorbis_synthesis_pcmout(vorbis_dsp_state *, float ***) { return 0; }
int vorbis_synthesis_read(vorbis_dsp_state *, int) { return OV_EINVAL; }
int vorbis_synthesis(vorbis_block *, ogg_packet *) { return OV_ENOTVORBIS; }
