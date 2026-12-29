"""Unit tests for song.ini, .chart, .mid parsers, and DrumBeats VR MIDI export."""

import io
from pathlib import Path

import mido
import pytest

from dbvr_auto.chart_parser import parse_chart_file
from dbvr_auto.dbvr_midi import DBVR_PPQ, export_difficulty_midi_bytes
from dbvr_auto.metadata import parse_song_ini
from dbvr_auto.midi_parser import parse_midi_file
from dbvr_auto.models import DrumPiece

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_NIRVANA_DIR = (
    REPO_ROOT / "Sample" / "Nirvana - Smells Like Teen Spirit (metalli3212, highfine)"
)


def _read_midi_notes(midi_bytes: bytes) -> tuple[mido.MidiFile, list[tuple[int, int, int]]]:
    mid = mido.MidiFile(file=io.BytesIO(midi_bytes))
    assert mid.type == 1
    assert len(mid.tracks) == 2
    assert mid.ticks_per_beat == DBVR_PPQ
    hits = []
    abs_tick = 0
    active: dict[int, int] = {}
    for msg in mid.tracks[1]:
        abs_tick += msg.time
        if msg.type == "note_on" and msg.velocity > 0:
            assert msg.channel == 0
            assert msg.note not in active, f"Overlapping note {msg.note} at tick {abs_tick}"
            active[msg.note] = abs_tick
            hits.append((abs_tick, msg.note, msg.velocity))
        elif msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
            assert msg.note in active, f"Stray note_off {msg.note} at tick {abs_tick}"
            assert abs_tick > active[msg.note]
            del active[msg.note]
    assert not active, f"Unclosed notes: {active}"
    return mid, hits


@pytest.mark.skipif(not SAMPLE_NIRVANA_DIR.exists(), reason="Sample Nirvana folder not present")
def test_nirvana_sample_chart_and_ini():
    chart = parse_chart_file(SAMPLE_NIRVANA_DIR / "notes.chart")
    meta = parse_song_ini(SAMPLE_NIRVANA_DIR / "song.ini", chart_meta=chart.chart_meta)

    assert meta.title == "Smells Like Teen Spirit"
    assert meta.artist == "Nirvana"
    assert meta.genre == "Grunge"
    assert meta.charter == "metalli3212, highfine"
    assert meta.preview_start_ms == 38777

    assert list(chart.difficulties.keys()) == ["expert"]
    assert len(chart.star_power["expert"]) == 13

    midi_bytes = export_difficulty_midi_bytes(chart, "expert", blue_cymbal_mode="auto")
    mid, hits = _read_midi_notes(midi_bytes)

    counts: dict[int, int] = {}
    for _, n, _ in hits:
        counts[n] = counts.get(n, 0) + 1

    # Verify exact DrumBeats VR mapping on Nirvana sample:
    assert counts[36] == 718  # Kick
    assert counts[38] == 450  # Snare
    assert counts[51] == 672  # Closed Hi-Hat (Yellow + 66)
    assert counts[71] == 20   # High Tom (Yellow without 66: 692 - 672 = 20)
    assert counts[69] == 2    # Mid Tom (Blue without 67: 13 - 11 = 2)
    assert counts[77] == 11   # Left Cymbal (11 isolated Blue Cymbals -> auto Left Cymbal)
    assert counts[79] == 165  # Right Cymbal (Green + 68)
    assert counts[35] == 13   # Golden Notes (Star Power)
    assert 65 not in counts   # All 165 green notes in this chart have cymbal flag 68


def test_chart_offset_and_ghost_accent_toms(tmp_path: Path):
    chart_text = """
[Song]
{
  Name = "Test"
  Resolution = 192
  Offset = 0.5
}
[SyncTrack]
{
  0 = TS 4
  0 = B 120000
}
[EasyDrums]
{
  0 = N 0 0
  192 = N 1 0
  192 = N 40 0
  384 = N 2 0
  576 = N 3 0
  768 = N 4 0
  960 = N 3 0
  960 = N 67 0
  1152 = N 3 0
  1152 = N 67 0
  1344 = N 3 0
  1344 = N 67 0
  0 = S 2 384
}
"""
    p = tmp_path / "notes.chart"
    p.write_text(chart_text, encoding="utf-8")

    chart = parse_chart_file(p)
    midi_bytes = export_difficulty_midi_bytes(chart, "easy", blue_cymbal_mode="auto")
    mid, hits = _read_midi_notes(midi_bytes)

    # 0.5s offset -> 1 lead-in beat (480 ticks) at 500,000 us/beat
    tempo_msgs = [m for m in mid.tracks[0] if m.type == "set_tempo"]
    assert tempo_msgs[0].tempo == 500_000
    assert tempo_msgs[0].time == 0

    # Verify shifted ticks (+480) and tom order High(71) -> Mid(69) -> Low(65)
    by_tick = {(t, n): v for t, n, v in hits}
    assert by_tick[(480, 36)] == 100   # Kick at 0 + 480
    assert by_tick[(480, 35)] == 100   # Star power at 0 + 480
    assert by_tick[(960, 38)] == 1     # Ghost snare (modifier 40) -> velocity 1
    assert by_tick[(1440, 71)] == 100  # Yellow tom -> High Tom (71)
    assert by_tick[(1920, 69)] == 100  # Blue tom -> Mid Tom (69)
    assert by_tick[(2400, 65)] == 100  # Green tom -> Low Tom (65)
    # Consecutive blue cymbals 1 beat apart -> auto resolves to Ride (60)
    assert by_tick[(2880, 60)] == 100
    assert by_tick[(3360, 60)] == 100
    assert by_tick[(3840, 60)] == 100


def test_midi_pro_drums_toms_open_hat_disco_and_all_difficulties(tmp_path: Path):
    mid = mido.MidiFile(type=1, ticks_per_beat=480)
    t0 = mido.MidiTrack()
    t0.append(mido.MetaMessage("set_tempo", tempo=500_000, time=0))
    t0.append(mido.MetaMessage("time_signature", numerator=4, denominator=4, time=0))
    t0.append(mido.MetaMessage("end_of_track", time=0))

    t1 = mido.MidiTrack()
    t1.append(mido.MetaMessage("track_name", name="PART DRUMS", time=0))

    # Build events as (abs_tick, msg)
    evts: list[tuple[int, mido.Message | mido.MetaMessage]] = [
        # Easy kick (60), Medium snare (73), Hard green cymbal (88)
        (0, mido.Message("note_on", note=60, velocity=100, time=0)),
        (60, mido.Message("note_off", note=60, velocity=0, time=0)),
        (0, mido.Message("note_on", note=73, velocity=100, time=0)),
        (60, mido.Message("note_off", note=73, velocity=0, time=0)),
        (0, mido.Message("note_on", note=88, velocity=100, time=0)),
        (60, mido.Message("note_off", note=88, velocity=0, time=0)),
        # Expert:
        # tick 0: Expert+ kick (95) + closed hi-hat (98, no tom marker)
        (0, mido.Message("note_on", note=95, velocity=100, time=0)),
        (60, mido.Message("note_off", note=95, velocity=0, time=0)),
        (0, mido.Message("note_on", note=98, velocity=100, time=0)),
        (60, mido.Message("note_off", note=98, velocity=0, time=0)),
        # tick 480: Open Hi-Hat via Phase Shift sysex (phrase 0x05, diff=3 or clipped 0x7F)
        (480, mido.Message("sysex", data=[0x50, 0x53, 0x00, 0x00, 0x7F, 0x05, 0x01], time=0)),
        (480, mido.Message("note_on", note=98, velocity=100, time=0)),
        (540, mido.Message("note_off", note=98, velocity=0, time=0)),
        (540, mido.Message("sysex", data=[0x50, 0x53, 0x00, 0x00, 0x7F, 0x05, 0x00], time=0)),
        # tick 960..1920: Descending tom fill with tom markers 110, 111, 112 (placed AFTER note at same tick to verify 2-pass!)
        (960, mido.Message("note_on", note=98, velocity=100, time=0)),
        (960, mido.Message("note_on", note=110, velocity=100, time=0)),
        (1020, mido.Message("note_off", note=98, velocity=0, time=0)),
        (1020, mido.Message("note_off", note=110, velocity=0, time=0)),
        (1440, mido.Message("note_on", note=99, velocity=100, time=0)),
        (1440, mido.Message("note_on", note=111, velocity=100, time=0)),
        (1500, mido.Message("note_off", note=99, velocity=0, time=0)),
        (1500, mido.Message("note_off", note=111, velocity=0, time=0)),
        (1920, mido.Message("note_on", note=100, velocity=100, time=0)),
        (1920, mido.Message("note_on", note=112, velocity=100, time=0)),
        (1980, mido.Message("note_off", note=100, velocity=0, time=0)),
        (1980, mido.Message("note_off", note=112, velocity=0, time=0)),
        # tick 2400: Ghost snare (vel=1) + Disco flip on Expert at 2880
        (2400, mido.Message("note_on", note=97, velocity=1, time=0)),
        (2460, mido.Message("note_off", note=97, velocity=0, time=0)),
        (2880, mido.MetaMessage("text", text="[mix 3 drums0d]", time=0)),
        (2880, mido.Message("note_on", note=97, velocity=100, time=0)),  # flipped -> Hi-Hat!
        (2880, mido.Message("note_on", note=98, velocity=100, time=0)),  # flipped -> Snare!
        (2940, mido.Message("note_off", note=97, velocity=0, time=0)),
        (2940, mido.Message("note_off", note=98, velocity=0, time=0)),
        # Star power (116) from 0 to 960
        (0, mido.Message("note_on", note=116, velocity=100, time=0)),
        (960, mido.Message("note_off", note=116, velocity=0, time=0)),
    ]
    evts.sort(key=lambda x: x[0])
    last = 0
    for tk, msg in evts:
        msg.time = tk - last
        t1.append(msg)
        last = tk
    t1.append(mido.MetaMessage("end_of_track", time=0))

    mid.tracks.extend([t0, t1])
    midi_path = tmp_path / "notes.mid"
    mid.save(midi_path)

    parsed = parse_midi_file(midi_path)
    assert set(parsed.difficulties.keys()) == {"easy", "medium", "hard", "expert"}

    ex_bytes = export_difficulty_midi_bytes(parsed, "expert")
    _, hits = _read_midi_notes(ex_bytes)
    by_tick = {(t, n): v for t, n, v in hits}

    assert by_tick[(0, 36)] == 100     # Expert+ kick
    assert by_tick[(0, 51)] == 100     # Closed Hi-Hat
    assert by_tick[(0, 35)] == 100     # Star power
    assert by_tick[(480, 55)] == 100   # Open Hi-Hat via sysex
    assert by_tick[(960, 71)] == 100   # High Tom (110)
    assert by_tick[(1440, 69)] == 100  # Mid Tom (111)
    assert by_tick[(1920, 65)] == 100  # Low Tom (112)
    assert by_tick[(2400, 38)] == 1    # Ghost snare
    assert by_tick[(2880, 51)] == 100  # Disco flip Red -> Hi-Hat
    assert by_tick[(2880, 38)] == 100  # Disco flip Yellow -> Snare
