//! The neural models, each with exactly the processing the original's tool had around it: see NOTES.md.

mod deep_filter;
mod dpdfnet;
mod litert;
mod onnx;
mod rnnoise;
mod silero;
mod spleeter;

pub use deep_filter::DeepFilter;
pub use dpdfnet::DpdfNet;
pub use rnnoise::{rnnoise, RNNOISE_SAMPLE_RATE};
pub use silero::{Hearing, Silero, SileroSettings};
pub use spleeter::Spleeter;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum NeuralError {
    Cancelled,
    /// The clip is shorter than the model's own delay, so nothing is left of it.
    TooShort,
    Failed(String),
}

impl std::fmt::Display for NeuralError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            NeuralError::Cancelled => f.write_str("cancelled"),
            NeuralError::TooShort => f.write_str("The audio is too short for noise removal."),
            NeuralError::Failed(message) => f.write_str(message),
        }
    }
}

impl std::error::Error for NeuralError {}
