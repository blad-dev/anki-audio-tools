/* C ABI over Praat 6.1.38 (parselmouth 0.4.7's Praat), for crates/praat.
 *
 * Errors: functions that can fail return NULL or 0 and copy Praat's message, NUL-terminated
 * and cut to err_len, into err. Praat keeps global state (its error buffer, allocation
 * counters): callers serialize every call, including sae_praat_sound_free. */
#ifndef SAE_PRAAT_H
#define SAE_PRAAT_H

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct SaePraatSound SaePraatSound;

typedef struct {
	size_t channels;
	size_t frames;
	double sample_rate;
	double xmin;
	double xmax;
} SaePraatSoundInfo;

/* Sound_to_Pitch_ac's arguments, as parselmouth's Sound.to_pitch_ac passes them
 * (periods per window 3.0). time_step 0 lets Praat choose. */
typedef struct {
	double time_step;
	double pitch_floor;
	double pitch_ceiling;
	int max_candidates;
	int very_accurate;
	double silence_threshold;
	double voicing_threshold;
	double octave_cost;
	double octave_jump_cost;
	double voiced_unvoiced_cost;
} SaePraatPitchParams;

/* Frame times and one value per frame; free with sae_praat_series_free. */
typedef struct {
	double *times;
	double *values;
	size_t len;
} SaePraatSeries;

/* Praat's own readers: WAV, AIFF, NeXT/Sun, NIST, FLAC, MP3 (not Ogg or MP4). */
SaePraatSound *sae_praat_sound_read(const char *path_utf8, char *err, size_t err_len);
/* channels arrays of frames samples each (planar), starting at time 0. */
SaePraatSound *sae_praat_sound_from_samples(const double *const *channels, size_t channel_count,
	size_t frames, double sample_rate, char *err, size_t err_len);
void sae_praat_sound_free(SaePraatSound *sound);
void sae_praat_sound_info(const SaePraatSound *sound, SaePraatSoundInfo *info);
const double *sae_praat_sound_channel(const SaePraatSound *sound, size_t channel);

/* The selected candidate's frequency per frame; 0 where unvoiced. */
int sae_praat_pitch_ac(const SaePraatSound *sound, const SaePraatPitchParams *params,
	SaePraatSeries *out, char *err, size_t err_len);
/* The intensity in dB per frame. time_step 0 lets Praat choose. */
int sae_praat_intensity(const SaePraatSound *sound, double minimum_pitch, double time_step,
	int subtract_mean, SaePraatSeries *out, char *err, size_t err_len);
/* The sound of "To Manipulation", "Extract pitch tier" and "To Sound (sine)", one after the other. */
int sae_praat_pitch_tier_sine(const SaePraatSound *sound, double time_step, double pitch_floor,
	double pitch_ceiling, double sample_rate, SaePraatSeries *out, char *err, size_t err_len);
void sae_praat_series_free(SaePraatSeries *series);

#ifdef __cplusplus
}
#endif

#endif
