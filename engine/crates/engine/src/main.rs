//! snappy-engine: the long-running audio process (SPEC §5.1).
//!
//! Reads newline-delimited JSON requests on stdin, writes replies on stdout, logs on stderr.
//! Interactive jobs run at once, one per field key: a newer job for the same key cancels the
//! older one. Background jobs run one at a time on their own thread. The process exits when
//! stdin closes, on `shutdown`, and (Linux) when its parent dies.

mod analysis;
mod denoise;
mod early_cut;
mod export;
mod health;
mod hum;
mod jobs;
mod loudness;
mod pauses;

use std::io::{BufRead, Write};
use std::sync::Mutex;

use serde::Serialize;
use snappy_protocol::{EngineError, ErrorCode, ErrorResponse, Incoming, OkResponse, ReadyEvent};

pub const VERSION: &str = env!("CARGO_PKG_VERSION");
pub const CAPABILITIES: [&str; 8] = ["probe", "render", "analyze", "svg", "export", "warm", "stats", "health"];

static STDOUT: Mutex<()> = Mutex::new(());

/// Writes one protocol line; replies from job threads never interleave.
pub fn emit<T: Serialize>(message: &T) {
    let mut line = serde_json::to_string(message).expect("serializable");
    line.push('\n');
    let _guard = STDOUT.lock().unwrap_or_else(|e| e.into_inner());
    let mut out = std::io::stdout().lock();
    if out.write_all(line.as_bytes()).and_then(|_| out.flush()).is_err() {
        // Python is gone.
        std::process::exit(0);
    }
}

pub fn emit_ok(id: u64, ok: serde_json::Value) {
    emit(&OkResponse { id, ok });
}

/// A progress message for request `id` (SPEC §5.1 Protocol).
pub fn emit_progress(id: u64, progress: serde_json::Value) {
    emit(&serde_json::json!({ "id": id, "progress": progress }));
}

pub fn emit_error(id: u64, code: ErrorCode, message: impl Into<String>, detail: Option<serde_json::Value>) {
    emit(&ErrorResponse {
        id,
        error: EngineError {
            code,
            message: message.into(),
            detail,
        },
    });
}

#[cfg(target_os = "linux")]
fn die_with_parent() {
    unsafe {
        libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGKILL);
        if libc::getppid() == 1 {
            std::process::exit(0);
        }
    }
}

#[cfg(not(target_os = "linux"))]
fn die_with_parent() {}

/// Large pieces of memory go back to the system when they are freed. By itself glibc keeps up to 32 MB of each size it
/// has seen, and in every thread's own heap.
fn return_large_memory() {
    #[cfg(all(target_os = "linux", target_env = "gnu"))]
    // SAFETY: called before any other thread runs.
    unsafe {
        libc::mallopt(libc::M_MMAP_THRESHOLD, 1 << 20);
    }
}

fn main() {
    die_with_parent();
    return_large_memory();
    snappy_media::quiet_logs();
    emit(&ReadyEvent::new(VERSION, &CAPABILITIES));

    let scheduler = jobs::Scheduler::new();
    let stdin = std::io::stdin();
    for line in stdin.lock().lines() {
        let Ok(line) = line else { break };
        if line.trim().is_empty() {
            continue;
        }
        match snappy_protocol::parse_incoming(&line) {
            Ok(Incoming::Request(request)) => scheduler.submit(request),
            Ok(Incoming::Control(control)) => {
                if !scheduler.control(&control) {
                    break;
                }
            }
            Err(error) => emit_error(0, ErrorCode::Protocol, format!("invalid message: {error}"), None),
        }
    }
    std::process::exit(0);
}
