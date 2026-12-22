//! RNNoise 0.2 with what the original's `rnnoise-cli` did around it. Its weights are compiled in: nothing to load.

use std::ffi::{c_int, c_void};
use std::ptr::NonNull;
use std::sync::atomic::{AtomicI32, Ordering};

use crate::NeuralError;

pub const RNNOISE_SAMPLE_RATE: u32 = 48_000;
const FRAME: usize = 480;

extern "C" {
    fn rnnoise_create(model: *mut c_void) -> *mut c_void;
    fn rnnoise_destroy(state: *mut c_void);
    fn rnnoise_process_frame(state: *mut c_void, out: *mut f32, input: *const f32) -> f32;
    fn rnnoise_get_frame_size() -> c_int;
}

struct State(NonNull<c_void>);

impl State {
    fn new() -> Result<Self, NeuralError> {
        // SAFETY: no model means the one compiled in. The frame size is a constant of the library.
        let (state, frame) = unsafe { (rnnoise_create(std::ptr::null_mut()), rnnoise_get_frame_size()) };
        assert_eq!(frame as usize, FRAME);
        NonNull::new(state)
            .map(State)
            .ok_or_else(|| NeuralError::Failed("Could not initialize RNNoise state.".to_owned()))
    }

    fn process(&mut self, frame: &mut [f32; FRAME]) {
        // SAFETY: the state is live, and the library reads and writes one frame, which may be the same memory.
        unsafe { rnnoise_process_frame(self.0.as_ptr(), frame.as_mut_ptr(), frame.as_ptr()) };
    }
}

impl Drop for State {
    fn drop(&mut self) {
        // SAFETY: made by rnnoise_create() and not used again.
        unsafe { rnnoise_destroy(self.0.as_ptr()) }
    }
}

/// Gives `sink` the cleaned clip (48 kHz mono) piece by piece, as long as the noisy one. Polls `cancel`.
pub fn rnnoise(samples: &[i16], cancel: &AtomicI32, sink: &mut dyn FnMut(&[i16])) -> Result<(), NeuralError> {
    let mut state = State::new()?;
    for piece in samples.chunks(FRAME) {
        if cancel.load(Ordering::Relaxed) != 0 {
            return Err(NeuralError::Cancelled);
        }
        let mut frame = [0f32; FRAME]; // a last piece that is not whole is filled up with silence
        for (to, from) in frame.iter_mut().zip(piece) {
            *to = f32::from(*from);
        }
        state.process(&mut frame);
        let clean = frame.map(|s| s as i16); // clamps, then cuts the fraction off, as the program did
        sink(&clean[..piece.len()]);
    }
    Ok(())
}
