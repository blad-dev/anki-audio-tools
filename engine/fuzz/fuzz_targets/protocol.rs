//! Any line on stdin is a message or an error, never a crash.
#![no_main]

libfuzzer_sys::fuzz_target!(|line: &str| {
    let _ = snappy_protocol::parse_incoming(line);
});
