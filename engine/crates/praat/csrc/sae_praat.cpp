/* See sae_praat.h. Compiled with Praat's headers and definitions (crates/praat/build.rs). */
#include "sae_praat.h"

#include <cstdlib>
#include <cstring>
#include <exception>
#include <mutex>

#include "Intensity.h"
#include "Pitch.h"
#include "PitchTier_to_Sound.h"
#include "Pitch_to_PitchTier.h"
#include "Sound.h"
#include "Sound_to_Intensity.h"
#include "Sound_to_Pitch.h"
#include "melder.h"

struct SaePraatSound {
	autoSound sound;
};

namespace {

void initialize() {
	/* What parselmouth's praatlib_init does for computing (no menus, preferences or GUI). */
	static std::once_flag once;
	std::call_once(once, [] {
		Melder_init();
		Melder_batch = true;
	});
}

void copy_error(const char *message, char *err, size_t err_len) {
	if (!err || err_len == 0) return;
	std::strncpy(err, message ? message : "unknown Praat error", err_len - 1);
	err[err_len - 1] = '\0';
}

/* Runs body; on a Praat or C++ exception, copies its message into err and returns false. */
template <typename Body>
bool guarded(char *err, size_t err_len, Body body) {
	initialize();
	try {
		body();
		return true;
	} catch (MelderError) {
		conststring32 message = Melder_getError();
		copy_error(Melder_peek32to8(message), err, err_len);
		Melder_clearError();
	} catch (const std::exception &e) {
		copy_error(e.what(), err, err_len);
	} catch (...) {
		copy_error(nullptr, err, err_len);
	}
	return false;
}

bool to_series(const Sampled frames, const double *values, SaePraatSeries *out) {
	const size_t n = static_cast<size_t>(frames->nx);
	out->len = n;
	out->times = static_cast<double *>(std::malloc((n ? n : 1) * sizeof(double)));
	out->values = static_cast<double *>(std::malloc((n ? n : 1) * sizeof(double)));
	if (!out->times || !out->values) {
		sae_praat_series_free(out);
		return false;
	}
	for (size_t i = 0; i < n; i++) {
		out->times[i] = Sampled_indexToX(frames, static_cast<integer>(i) + 1);
		out->values[i] = values[i];
	}
	return true;
}

}  // namespace

extern "C" {

SaePraatSound *sae_praat_sound_read(const char *path_utf8, char *err, size_t err_len) {
	SaePraatSound *result = nullptr;
	guarded(err, err_len, [&] {
		structMelderFile file {};
		Melder_pathToFile(Melder_peek8to32(path_utf8), &file);
		autoSound sound = Sound_readFromSoundFile(&file);
		result = new SaePraatSound { std::move(sound) };
	});
	return result;
}

SaePraatSound *sae_praat_sound_from_samples(const double *const *channels, size_t channel_count,
	size_t frames, double sample_rate, char *err, size_t err_len) {
	SaePraatSound *result = nullptr;
	guarded(err, err_len, [&] {
		if (channel_count == 0 || frames == 0) Melder_throw(U"A sound needs at least one channel and one sample.");
		if (!(sample_rate > 0.0)) Melder_throw(U"The sample rate must be positive.");
		/* As parselmouth's Sound(values, sampling_frequency, start_time=0). */
		autoSound sound = Sound_create(static_cast<integer>(channel_count), 0.0, frames / sample_rate,
			static_cast<integer>(frames), 1.0 / sample_rate, 0.5 / sample_rate);
		for (size_t c = 0; c < channel_count; c++)
			std::memcpy(&sound->z[static_cast<integer>(c) + 1][1], channels[c], frames * sizeof(double));
		result = new SaePraatSound { std::move(sound) };
	});
	return result;
}

void sae_praat_sound_free(SaePraatSound *sound) {
	delete sound;
}

void sae_praat_sound_info(const SaePraatSound *sound, SaePraatSoundInfo *info) {
	const Sound s = sound->sound.get();
	info->channels = static_cast<size_t>(s->ny);
	info->frames = static_cast<size_t>(s->nx);
	info->sample_rate = 1.0 / s->dx;
	info->xmin = s->xmin;
	info->xmax = s->xmax;
}

const double *sae_praat_sound_channel(const SaePraatSound *sound, size_t channel) {
	return &sound->sound->z[static_cast<integer>(channel) + 1][1];
}

int sae_praat_pitch_ac(const SaePraatSound *sound, const SaePraatPitchParams *p, SaePraatSeries *out,
	char *err, size_t err_len) {
	*out = SaePraatSeries {};
	return guarded(err, err_len, [&] {
		if (p->max_candidates <= 1) Melder_throw(U"Your maximum number of candidates should be greater than 1.");
		autoPitch pitch = Sound_to_Pitch_ac(sound->sound.get(), p->time_step, p->pitch_floor, 3.0,
			p->max_candidates, p->very_accurate, p->silence_threshold, p->voicing_threshold, p->octave_cost,
			p->octave_jump_cost, p->voiced_unvoiced_cost, p->pitch_ceiling);
		autoVEC frequencies = raw_VEC(pitch->nx);
		for (integer i = 1; i <= pitch->nx; i++)
			frequencies[i] = pitch->frames[i].candidates[1].frequency;
		if (!to_series(pitch.get(), &frequencies[1], out)) Melder_throw(U"Out of memory.");
	});
}

int sae_praat_intensity(const SaePraatSound *sound, double minimum_pitch, double time_step,
	int subtract_mean, SaePraatSeries *out, char *err, size_t err_len) {
	*out = SaePraatSeries {};
	return guarded(err, err_len, [&] {
		autoIntensity intensity = Sound_to_Intensity(sound->sound.get(), minimum_pitch, time_step, subtract_mean != 0);
		if (!to_series(intensity.get(), &intensity->z[1][1], out)) Melder_throw(U"Out of memory.");
	});
}

int sae_praat_pitch_tier_sine(const SaePraatSound *sound, double time_step, double pitch_floor,
	double pitch_ceiling, double sample_rate, SaePraatSeries *out, char *err, size_t err_len) {
	*out = SaePraatSeries {};
	return guarded(err, err_len, [&] {
		if (pitch_ceiling <= pitch_floor) Melder_throw(U"The maximum pitch should be greater than the minimum pitch.");
		/* Sound_to_Manipulation without the pulses, which a PitchTier does not need. */
		autoSound mono = Sound_convertToMono(sound->sound.get());
		Vector_subtractMean(mono.get());
		autoPitch pitch = Sound_to_Pitch(mono.get(), time_step, pitch_floor, pitch_ceiling);
		autoPitchTier tier = Pitch_to_PitchTier(pitch.get());
		autoSound sine = PitchTier_to_Sound_sine(tier.get(), 0.0, 0.0, sample_rate);
		if (!to_series(sine.get(), &sine->z[1][1], out)) Melder_throw(U"Out of memory.");
	});
}

void sae_praat_series_free(SaePraatSeries *series) {
	std::free(series->times);
	std::free(series->values);
	*series = SaePraatSeries {};
}

}  // extern "C"
