"""Unit & regression tests for the musical drum difficulty reducer."""

import io
from pathlib import Path

import mido
import pytest

from dbvr_auto.chart_parser import parse_chart_file
from dbvr_auto.dbvr_format import DBVRPackage
from dbvr_auto.dbvr_midi import resolve_chart_blue_cymbals
from dbvr_auto.difficulty_reducer import fill_missing_difficulties
from dbvr_auto.models import (
    DBVR_DEFAULT_VELOCITY,
    DBVR_GHOST_VELOCITY,
    DrumHit,
    DrumPiece,
    ParsedDrumChart,
    StarPowerPhrase,
    TempoEvent,
    TimeSigEvent,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_NIRVANA_CHART = (
    REPO_ROOT
    / "Sample"
    / "Nirvana - Smells Like Teen Spirit (metalli3212, highfine)"
    / "notes.chart"
)
SAMPLE_DUALITY_DBVR = REPO_ROOT / "Sample" / "TEST00029_Slipknot-Duality.dbvr"


def _assert_superset_invariant(chart: ParsedDrumChart) -> None:
    sets = {
        d: {(h.tick, h.piece) for h in chart.difficulties[d]}
        for d in ("easy", "medium", "hard", "expert")
    }
    assert sets["easy"] <= sets["medium"]
    assert sets["medium"] <= sets["hard"]
    assert sets["hard"] <= sets["expert"]


@pytest.mark.skipif(not SAMPLE_NIRVANA_CHART.exists(), reason="Sample Nirvana chart not present")
def test_nirvana_expert_generates_progressive_emh_and_superset():
    chart = resolve_chart_blue_cymbals(parse_chart_file(SAMPLE_NIRVANA_CHART), mode="auto")
    assert list(chart.difficulties.keys()) == ["expert"]

    updated, native, generated = fill_missing_difficulties(chart)
    assert native == ["expert"]
    assert generated == ["easy", "medium", "hard"]

    _assert_superset_invariant(updated)

    n_e = len(updated.difficulties["easy"])
    n_m = len(updated.difficulties["medium"])
    n_h = len(updated.difficulties["hard"])
    n_x = len(updated.difficulties["expert"])

    assert 0 < n_e < n_m < n_h < n_x
    assert 0.25 * n_x <= n_e <= 0.45 * n_x
    assert 0.50 * n_x <= n_m <= 0.75 * n_x
    assert 0.75 * n_x <= n_h <= 0.95 * n_x

    # All 11 isolated Left Crash chorus accents stay preserved across all 4 tiers
    for d in ("easy", "medium", "hard", "expert"):
        left_crashes = [h for h in updated.difficulties[d] if h.piece == DrumPiece.LEFT_CYMBAL]
        assert len(left_crashes) == 11
        assert len(updated.star_power[d]) == 13


@pytest.mark.skipif(not SAMPLE_DUALITY_DBVR.exists(), reason="Sample Duality .dbvr not present")
def test_slipknot_duality_downbeat_crash_and_superset():
    pkg = DBVRPackage.read(SAMPLE_DUALITY_DBVR)
    mid = mido.MidiFile(file=io.BytesIO(pkg.entry_map()["SLIPKNOT-Duality-EXv1.mid"]))
    note_to_piece = {p.value: p for p in DrumPiece if p.value > 0}
    tempos, tsigs, hits = [], [], []
    abs_t = 0
    for m in mid.tracks[0]:
        abs_t += m.time
        if m.type == "set_tempo":
            tempos.append(TempoEvent(abs_t, m.tempo))
        elif m.type == "time_signature":
            tsigs.append(TimeSigEvent(abs_t, m.numerator, m.denominator))
    abs_t = 0
    for m in mid.tracks[1]:
        abs_t += m.time
        if m.type == "note_on" and m.velocity > 0 and m.note in note_to_piece:
            hits.append(DrumHit(abs_t, note_to_piece[m.note], m.velocity))

    chart = ParsedDrumChart(mid.ticks_per_beat, 0.0, tempos, tsigs, {"expert": hits}, {}, "midi")
    updated, _, _ = fill_missing_difficulties(chart)
    _assert_superset_invariant(updated)

    # Tick 21600 is the iconic Beat-1 Kick + Snare + Right Cymbal downbeat after the intro:
    # Medium and Easy MUST preserve Kick + Right Cymbal (not drop the Crash!).
    for d in ("medium", "easy"):
        at_21600 = {h.piece for h in updated.difficulties[d] if h.tick == 21600}
        assert at_21600 == {DrumPiece.KICK, DrumPiece.RIGHT_CYMBAL}


def test_fast_punk_190bpm_no_offgrid_sixteenths_and_clean_fills():
    hits: list[DrumHit] = []
    for bar in range(4):
        base = bar * 1920
        for e in range(8):
            hits.append(DrumHit(base + e * 240, DrumPiece.CLOSED_HAT))
        hits.extend(
            [
                DrumHit(base + 0, DrumPiece.KICK),
                DrumHit(base + 480, DrumPiece.SNARE),
                DrumHit(base + 960, DrumPiece.KICK),
                DrumHit(base + 1440, DrumPiece.SNARE),
            ]
        )
    # Bar 4: 16th-note descending tom fill
    fill_base = 4 * 1920
    for i, pc in enumerate(
        [DrumPiece.SNARE] * 4
        + [DrumPiece.HIGH_TOM] * 4
        + [DrumPiece.MID_TOM] * 4
        + [DrumPiece.LOW_TOM] * 4
    ):
        hits.append(DrumHit(fill_base + i * 120, pc))

    chart = ParsedDrumChart(
        480,
        0.0,
        [TempoEvent(0, int(60_000_000 / 190))],
        [TimeSigEvent(0, 4, 4)],
        {"expert": hits},
        {},
        "midi",
    )
    updated, _, _ = fill_missing_difficulties(chart)
    _assert_superset_invariant(updated)

    # Hard fill lands strictly on exact 8th-note grid (0, 240, 480, ..., 1680) - no 1800 straggler!
    hard_fill = [(h.tick - fill_base, h.piece) for h in updated.difficulties["hard"] if h.tick >= fill_base]
    assert hard_fill == [
        (0, DrumPiece.SNARE),
        (240, DrumPiece.SNARE),
        (480, DrumPiece.HIGH_TOM),
        (720, DrumPiece.HIGH_TOM),
        (960, DrumPiece.MID_TOM),
        (1200, DrumPiece.MID_TOM),
        (1440, DrumPiece.LOW_TOM),
        (1680, DrumPiece.LOW_TOM),
    ]
    # Medium & Easy fills land strictly on quarter-note descent (0, 480, 960, 1440)
    expected_q_fill = [
        (0, DrumPiece.SNARE),
        (480, DrumPiece.HIGH_TOM),
        (960, DrumPiece.MID_TOM),
        (1440, DrumPiece.LOW_TOM),
    ]
    for d in ("medium", "easy"):
        got_fill = [(h.tick - fill_base, h.piece) for h in updated.difficulties[d] if h.tick >= fill_base]
        assert got_fill == expected_q_fill


def test_compound_6_8_meter_pulses_on_beats_1_and_4():
    # 6/8 bar = 1440 ticks (6 eighths * 240 ticks). Dotted-quarter pulses are 0 (beat 1) and 720 (beat 4).
    hits: list[DrumHit] = []
    for bar in range(4):
        base = bar * 1440
        for e in range(6):
            hits.append(DrumHit(base + e * 240, DrumPiece.CLOSED_HAT))
        hits.append(DrumHit(base + 0, DrumPiece.KICK))
        # Use HIGH_TOM (not Snare) on beat 4 to prove compound pulse detection, not Snare special-casing
        hits.append(DrumHit(base + 720, DrumPiece.HIGH_TOM))

    chart = ParsedDrumChart(
        480, 0.0, [TempoEvent(0, 600_000)], [TimeSigEvent(0, 6, 8)], {"expert": hits}, {}, "midi"
    )
    updated, _, _ = fill_missing_difficulties(chart)
    _assert_superset_invariant(updated)

    easy_bar1 = [(h.tick, h.piece) for h in updated.difficulties["easy"] if h.tick < 1440]
    assert easy_bar1 == [(0, DrumPiece.KICK), (0, DrumPiece.CLOSED_HAT), (720, DrumPiece.HIGH_TOM)]


def test_slow_72bpm_funk_keeps_syncopated_kick_on_hard():
    hits: list[DrumHit] = []
    for bar in range(4):
        base = bar * 1920
        for e in range(8):
            hits.append(DrumHit(base + e * 240, DrumPiece.CLOSED_HAT))
        for k in (0, 360, 840, 960):
            hits.append(DrumHit(base + k, DrumPiece.KICK))
        hits.extend([DrumHit(base + 480, DrumPiece.SNARE), DrumHit(base + 1440, DrumPiece.SNARE)])

    chart = ParsedDrumChart(
        480,
        0.0,
        [TempoEvent(0, int(60_000_000 / 72))],
        [TimeSigEvent(0, 4, 4)],
        {"expert": hits},
        {},
        "midi",
    )
    updated, _, _ = fill_missing_difficulties(chart)
    _assert_superset_invariant(updated)

    hard_kicks_bar1 = [h.tick for h in updated.difficulties["hard"] if h.tick < 1920 and h.piece == DrumPiece.KICK]
    med_kicks_bar1 = [h.tick for h in updated.difficulties["medium"] if h.tick < 1920 and h.piece == DrumPiece.KICK]
    assert 360 in hard_kicks_bar1
    assert med_kicks_bar1 == [0, 960]


def test_ride_groove_stays_ride_on_easy_after_pre_resolution():
    # Steady 8th-note Blue Cymbal Ride groove + Snare on 2 & 4
    hits: list[DrumHit] = []
    for bar in range(4):
        base = bar * 1920
        for e in range(8):
            hits.append(DrumHit(base + e * 240, DrumPiece.BLUE_CYMBAL_AUTO))
        hits.extend(
            [
                DrumHit(base + 0, DrumPiece.KICK),
                DrumHit(base + 480, DrumPiece.SNARE),
                DrumHit(base + 960, DrumPiece.KICK),
                DrumHit(base + 1440, DrumPiece.SNARE),
            ]
        )
    chart = ParsedDrumChart(
        480, 0.0, [TempoEvent(0, 500_000)], [TimeSigEvent(0, 4, 4)], {"expert": hits}, {}, "chart"
    )
    resolved = resolve_chart_blue_cymbals(chart, mode="auto")
    updated, _, _ = fill_missing_difficulties(resolved)
    _assert_superset_invariant(updated)

    # Every tier must keep RIDE (never accidentally morph into LEFT_CYMBAL on Easy!)
    for d in ("easy", "medium", "hard", "expert"):
        pieces = {h.piece for h in updated.difficulties[d]}
        assert DrumPiece.RIDE in pieces
        assert DrumPiece.LEFT_CYMBAL not in pieces


def test_preserves_all_native_difficulties_untouched():
    expert_hits = [DrumHit(tick=0, piece=DrumPiece.KICK), DrumHit(tick=480, piece=DrumPiece.SNARE)]
    hard_hits = [DrumHit(tick=0, piece=DrumPiece.KICK)]
    med_hits = [DrumHit(tick=480, piece=DrumPiece.SNARE)]
    easy_hits = [DrumHit(tick=960, piece=DrumPiece.CLOSED_HAT)]

    chart = ParsedDrumChart(
        ticks_per_beat=480,
        tempos=[TempoEvent(0, 500_000)],
        time_sigs=[TimeSigEvent(0, 4, 4)],
        difficulties={"easy": easy_hits, "medium": med_hits, "hard": hard_hits, "expert": expert_hits},
        star_power={},
        source_format="midi",
    )
    updated, native, generated = fill_missing_difficulties(chart)
    assert native == ["easy", "medium", "hard", "expert"]
    assert generated == []
    assert updated.difficulties["easy"] == easy_hits
    assert updated.difficulties["medium"] == med_hits
    assert updated.difficulties["hard"] == hard_hits
    assert updated.difficulties["expert"] == expert_hits


def test_preserves_native_hard_and_only_generates_easy_medium():
    expert_hits = (
        [DrumHit(tick=i * 120, piece=DrumPiece.KICK) for i in range(16)]
        + [DrumHit(tick=i * 240, piece=DrumPiece.CLOSED_HAT) for i in range(8)]
        + [DrumHit(tick=480, piece=DrumPiece.SNARE), DrumHit(tick=1440, piece=DrumPiece.SNARE)]
    )
    native_hard = [
        DrumHit(tick=0, piece=DrumPiece.KICK),
        DrumHit(tick=480, piece=DrumPiece.SNARE),
        DrumHit(tick=960, piece=DrumPiece.KICK),
        DrumHit(tick=1440, piece=DrumPiece.SNARE),
    ]
    chart = ParsedDrumChart(
        ticks_per_beat=480,
        tempos=[TempoEvent(0, 500_000)],
        time_sigs=[TimeSigEvent(0, 4, 4)],
        difficulties={"hard": native_hard, "expert": expert_hits},
        star_power={"expert": [StarPowerPhrase(0, 960)], "hard": [StarPowerPhrase(0, 960)]},
        source_format="midi",
    )
    updated, native, generated = fill_missing_difficulties(chart)
    assert native == ["hard", "expert"]
    assert generated == ["easy", "medium"]
    assert updated.difficulties["hard"] == native_hard
    assert updated.difficulties["expert"] == expert_hits
    assert len(updated.difficulties["medium"]) > 0
    assert len(updated.difficulties["easy"]) > 0


def test_drops_ghosts_and_prevents_kick_snare_clash_on_easy_and_medium():
    hits = [
        DrumHit(tick=0, piece=DrumPiece.KICK),
        DrumHit(tick=0, piece=DrumPiece.CLOSED_HAT),
        DrumHit(tick=120, piece=DrumPiece.SNARE, velocity=DBVR_GHOST_VELOCITY),
        DrumHit(tick=480, piece=DrumPiece.KICK),
        DrumHit(tick=480, piece=DrumPiece.SNARE),
        DrumHit(tick=480, piece=DrumPiece.CLOSED_HAT),
        DrumHit(tick=960, piece=DrumPiece.KICK),
        DrumHit(tick=960, piece=DrumPiece.CLOSED_HAT),
        DrumHit(tick=1440, piece=DrumPiece.SNARE),
        DrumHit(tick=1440, piece=DrumPiece.CLOSED_HAT),
    ]
    chart = ParsedDrumChart(
        ticks_per_beat=480,
        tempos=[TempoEvent(0, 500_000)],
        time_sigs=[TimeSigEvent(0, 4, 4)],
        difficulties={"expert": hits},
        star_power={},
        source_format="midi",
    )
    updated, _, _ = fill_missing_difficulties(chart)
    _assert_superset_invariant(updated)

    for d in ("hard", "medium", "easy"):
        assert all(h.velocity >= DBVR_DEFAULT_VELOCITY for h in updated.difficulties[d])
        assert all(h.tick != 120 for h in updated.difficulties[d])

    for d in ("medium", "easy"):
        at_480 = {h.piece for h in updated.difficulties[d] if h.tick == 480}
        assert DrumPiece.SNARE in at_480
        assert DrumPiece.KICK not in at_480

    easy_by_tick: dict[int, list[DrumPiece]] = {}
    for h in updated.difficulties["easy"]:
        easy_by_tick.setdefault(h.tick, []).append(h.piece)
    for tick, pieces in easy_by_tick.items():
        hand_pieces = [p for p in pieces if p != DrumPiece.KICK]
        assert len(hand_pieces) <= 1, f"Easy had >1 hand hit at tick {tick}: {pieces}"
