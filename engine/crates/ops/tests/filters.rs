//! Filter chains as the original's audio_commands.build_audio_filters wrote them (F-OPS-07).

use snappy_ops::{atempo_filters, duration_ms_from_us, edit_filter_chain, region_filter_graph, Edit};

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

#[test]
fn deleting_a_region_joins_what_is_before_and_after_it() {
    let graph = |start, end| region_filter_graph(3000, start, end, false).unwrap();
    assert_eq!(
        graph(1000, 1250),
        "asplit[b][c];[b]atrim=start=0.000:end=1.000,asetpts=PTS-STARTPTS[a0];\
         [c]atrim=start=1.250:end=3.000,asetpts=PTS-STARTPTS[a1];[a0][a1]concat=n=2:v=0:a=1"
    );
    assert_eq!(graph(0, 1250), "atrim=start=1.250,asetpts=PTS-STARTPTS");
    assert_eq!(graph(1000, 9999), "atrim=end=1.000,asetpts=PTS-STARTPTS"); // an end past the clip is the clip's
}

#[test]
fn deleting_the_rest_keeps_only_the_region() {
    assert_eq!(
        region_filter_graph(3000, 1000, 1250, true).unwrap(),
        "atrim=start=1.000:end=1.250,asetpts=PTS-STARTPTS"
    );
}

#[test]
fn an_empty_region_and_the_whole_clip_are_refused_with_the_originals_texts() {
    let refused = |start, end, keep| region_filter_graph(3000, start, end, keep).unwrap_err();
    assert_eq!(refused(500, 500, false), "Select a region before deleting it.");
    assert_eq!(refused(3000, 4000, true), "Select a region before deleting the rest.");
    assert_eq!(refused(0, 3000, false), "Cannot delete the whole audio clip.");
    assert_eq!(refused(0, 3001, true), "Selection already covers the whole audio clip.");
}

#[test]
fn a_speed_at_the_end_of_atempos_range_is_one_step() {
    assert_eq!(atempo_filters(2.0), ["atempo=2.000"]);
    assert_eq!(atempo_filters(0.5), ["atempo=0.500"]);
}

#[test]
fn what_is_as_good_as_unchanged_adds_no_filter() {
    let chain = |speed: f64, volume_db: f64| edit_filter_chain(1_000, &Edit { speed, volume_db });
    assert_eq!(chain(1.0 + 5e-10, 0.0), chain(1.0, 0.0));
    assert_ne!(chain(1.0 + 5e-9, 0.0), chain(1.0, 0.0));
    assert_ne!(chain(1.0, 1e-5), chain(1.0, 0.0)); // as math.isclose: nothing is close to 0
}

#[test]
fn a_duration_is_rounded_as_the_original_rounded_ffprobes() {
    let ms = [1_234_000, 2_000_600, 2_500, 3_500, 0, -5_000].map(duration_ms_from_us);
    assert_eq!(ms, [1_234, 2_001, 2, 4, 0, 0]);
}
