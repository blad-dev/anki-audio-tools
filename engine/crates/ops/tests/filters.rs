//! Filter chains as the original's audio_commands.build_audio_filters wrote them (F-OPS-07).

use snappy_ops::{atempo_filters, edit_filter_chain, Edit};

fn speed_filter_chain(duration_ms: u64, speed: f64) -> String {
    edit_filter_chain(duration_ms, &Edit { speed, volume_db: 0.0 })
}

#[test]
fn faster_on_a_three_second_clip_is_the_originals_chain() {
    assert_eq!(
        speed_filter_chain(3000, 1.5),
        "atrim=start=0.000:end=3.000,asetpts=PTS-STARTPTS,atempo=1.500"
    );
}

#[test]
fn unchanged_speed_adds_no_atempo() {
    assert_eq!(
        speed_filter_chain(2345, 1.0),
        "atrim=start=0.000:end=2.345,asetpts=PTS-STARTPTS"
    );
}

#[test]
fn speeds_outside_atempo_range_are_split_into_steps() {
    assert_eq!(atempo_filters(5.0), ["atempo=2.000", "atempo=2.000", "atempo=1.250"]);
    assert_eq!(atempo_filters(0.2), ["atempo=0.500", "atempo=0.500", "atempo=0.800"]);
    assert_eq!(atempo_filters(2.25), ["atempo=2.000", "atempo=1.125"]);
    // Python's "%.3f" rounds the exact binary value half to even.
    assert_eq!(atempo_filters(1.0005), ["atempo=1.000"]);
    assert_eq!(atempo_filters(0.6667), ["atempo=0.667"]);
    assert_eq!(atempo_filters(4.25), ["atempo=2.000", "atempo=2.000", "atempo=1.062"]);
}

#[test]
fn volume_comes_before_atempo_with_two_decimals() {
    let chain = |speed, volume_db| edit_filter_chain(2000, &Edit { speed, volume_db });
    assert_eq!(
        chain(1.0, -15.0),
        "atrim=start=0.000:end=2.000,asetpts=PTS-STARTPTS,volume=-15.00dB"
    );
    assert_eq!(
        chain(0.67, 7.125),
        "atrim=start=0.000:end=2.000,asetpts=PTS-STARTPTS,volume=7.12dB,atempo=0.670"
    );
    assert_eq!(chain(1.0, -0.0), "atrim=start=0.000:end=2.000,asetpts=PTS-STARTPTS");
}
