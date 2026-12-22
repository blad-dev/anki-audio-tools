//! onnxruntime 1.24.4, the one inside sherpa-onnx, without sherpa-onnx's code around it: a run can be stopped.

use std::ffi::{c_char, c_void, CStr};
use std::ptr::{null_mut, NonNull};

use crate::NeuralError;

extern "C" {
    fn snappy_onnx_load(model: *const c_void, size: usize, env: *mut *mut c_void, session: *mut *mut c_void) -> i32;
    fn snappy_onnx_free(env: *mut c_void, session: *mut c_void);
    fn snappy_onnx_new_run() -> *mut c_void;
    fn snappy_onnx_stop(run: *mut c_void);
    fn snappy_onnx_free_run(run: *mut c_void);
    fn snappy_onnx_run(
        session: *mut c_void,
        run: *mut c_void,
        input_name: *const c_char,
        output_name: *const c_char,
        input: *mut f32,
        output: *mut f32,
        count: usize,
        shape: *const i64,
        dimensions: usize,
    ) -> i32;
}

/// A model with one input and one output of the same shape.
pub(crate) struct Session {
    env: *mut c_void,
    session: *mut c_void,
    names: [&'static CStr; 2],
}

// SAFETY: onnxruntime's sessions may be used from any thread, also from several at once.
unsafe impl Send for Session {}
unsafe impl Sync for Session {}

impl Drop for Session {
    fn drop(&mut self) {
        // SAFETY: made by snappy_onnx_load (null if it failed, which is allowed) and not used again.
        unsafe { snappy_onnx_free(self.env, self.session) }
    }
}

impl Session {
    pub(crate) fn load(model: &[u8], names: [&'static CStr; 2]) -> Result<Self, NeuralError> {
        let mut made = Self {
            env: null_mut(),
            session: null_mut(),
            names,
        };
        // SAFETY: the bytes live until the call returns; the runtime copies what it keeps.
        let loaded = unsafe { snappy_onnx_load(model.as_ptr().cast(), model.len(), &mut made.env, &mut made.session) };
        if loaded == 0 {
            return Err(NeuralError::Failed("The model could not be loaded.".to_owned()));
        }
        Ok(made)
    }

    /// Whether it ran to the end.
    pub(crate) fn run(&self, run: &Run, input: &[f32], output: &mut [f32], shape: &[i64]) -> bool {
        assert_eq!(input.len(), output.len());
        assert_eq!(shape.iter().product::<i64>(), input.len() as i64);
        // SAFETY: both buffers have the shape's size and live until the call returns, and the runtime only reads the
        // input.
        unsafe {
            snappy_onnx_run(
                self.session,
                run.0.as_ptr(),
                self.names[0].as_ptr(),
                self.names[1].as_ptr(),
                input.as_ptr().cast_mut(),
                output.as_mut_ptr(),
                input.len(),
                shape.as_ptr(),
                shape.len(),
            ) != 0
        }
    }
}

/// Stops the runs it was given to.
pub(crate) struct Run(NonNull<c_void>);

// SAFETY: the runtime made the options' stop flag for another thread than the run's.
unsafe impl Sync for Run {}

impl Run {
    pub(crate) fn new() -> Result<Self, NeuralError> {
        // SAFETY: no conditions.
        NonNull::new(unsafe { snappy_onnx_new_run() })
            .map(Self)
            .ok_or_else(|| NeuralError::Failed("The model could not be started.".to_owned()))
    }

    pub(crate) fn stop(&self) {
        // SAFETY: the options are alive.
        unsafe { snappy_onnx_stop(self.0.as_ptr()) }
    }
}

impl Drop for Run {
    fn drop(&mut self) {
        // SAFETY: no run uses it any more: they borrow it.
        unsafe { snappy_onnx_free_run(self.0.as_ptr()) }
    }
}
