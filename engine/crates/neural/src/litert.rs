//! The part of LiteRT's C API (TensorFlow Lite's) that runs a model with one input and one output.

use std::ffi::{c_int, c_void};
use std::ptr::NonNull;

use crate::NeuralError;

extern "C" {
    fn TfLiteModelCreate(data: *const c_void, size: usize) -> *mut c_void;
    fn TfLiteModelDelete(model: *mut c_void);
    fn TfLiteInterpreterCreate(model: *const c_void, options: *const c_void) -> *mut c_void;
    fn TfLiteInterpreterDelete(interpreter: *mut c_void);
    fn TfLiteInterpreterAllocateTensors(interpreter: *mut c_void) -> c_int;
    fn TfLiteInterpreterInvoke(interpreter: *mut c_void) -> c_int;
    fn TfLiteInterpreterGetInputTensor(interpreter: *const c_void, index: i32) -> *mut c_void;
    fn TfLiteInterpreterGetOutputTensor(interpreter: *const c_void, index: i32) -> *const c_void;
    fn TfLiteTensorByteSize(tensor: *const c_void) -> usize;
    fn TfLiteTensorCopyFromBuffer(tensor: *mut c_void, data: *const c_void, size: usize) -> c_int;
    fn TfLiteTensorCopyToBuffer(tensor: *const c_void, data: *mut c_void, size: usize) -> c_int;
}

struct Model(NonNull<c_void>);

impl Drop for Model {
    fn drop(&mut self) {
        // SAFETY: made by TfLiteModelCreate and not used again.
        unsafe { TfLiteModelDelete(self.0.as_ptr()) }
    }
}

/// A model ready to run, with its own state.
pub(crate) struct Interpreter {
    raw: NonNull<c_void>,
    _model: Model, // the interpreter reads it, so it goes last: fields drop after Drop::drop
}

// SAFETY: an interpreter is not tied to the thread that made it; `&mut` keeps its calls one after the other.
unsafe impl Send for Interpreter {}

impl Interpreter {
    /// `model` is a .tflite file's content, aligned to 16 bytes.
    pub(crate) fn new(model: &'static [u8]) -> Result<Self, NeuralError> {
        assert_eq!(model.as_ptr() as usize % 16, 0, "unaligned model");
        // SAFETY: the model's bytes live forever; every pointer is checked before its use.
        unsafe {
            let model = TfLiteModelCreate(model.as_ptr().cast(), model.len());
            let model = Model(NonNull::new(model).ok_or_else(|| failed("read the model"))?);
            let raw = TfLiteInterpreterCreate(model.0.as_ptr(), std::ptr::null());
            let raw = NonNull::new(raw).ok_or_else(|| failed("prepare the model"))?;
            let interpreter = Self { raw, _model: model };
            check(TfLiteInterpreterAllocateTensors(raw.as_ptr()), "allocate the model")?;
            Ok(interpreter)
        }
    }

    /// Runs the model once. Both slices must be as long as the model's tensors.
    pub(crate) fn run(&mut self, input: &[f32], output: &mut [f32]) -> Result<(), NeuralError> {
        let raw = self.raw.as_ptr();
        // SAFETY: the copies check the sizes they get against the tensors' own.
        unsafe {
            let tensor = TfLiteInterpreterGetInputTensor(raw, 0);
            let size = std::mem::size_of_val(input);
            check(
                TfLiteTensorCopyFromBuffer(tensor, input.as_ptr().cast(), size),
                "fill the model's input",
            )?;
            check(TfLiteInterpreterInvoke(raw), "run the model")?;
            let tensor = TfLiteInterpreterGetOutputTensor(raw, 0);
            let size = std::mem::size_of_val(output);
            debug_assert_eq!(TfLiteTensorByteSize(tensor), size);
            check(
                TfLiteTensorCopyToBuffer(tensor, output.as_mut_ptr().cast(), size),
                "read the model's output",
            )
        }
    }
}

impl Drop for Interpreter {
    fn drop(&mut self) {
        // SAFETY: made by TfLiteInterpreterCreate and not used again.
        unsafe { TfLiteInterpreterDelete(self.raw.as_ptr()) }
    }
}

fn check(status: c_int, what: &str) -> Result<(), NeuralError> {
    if status == 0 {
        Ok(())
    } else {
        Err(failed(what))
    }
}

fn failed(what: &str) -> NeuralError {
    NeuralError::Failed(format!("Could not {what}."))
}
