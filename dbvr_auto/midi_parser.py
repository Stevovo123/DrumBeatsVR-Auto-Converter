"""Parser for Rock Band / Clone Hero / Rhythmverse `notes.mid` (`PART DRUMS`)."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

import mido

from dbvr_auto.models import (
    DBVR_ACCENT_VELOCITY,
    DBVR_DEFAULT_VELOCITY,
    DBVR_GHOST_VELOCITY,
    DrumHit,
    DrumPiece,
    ParsedDrumChart,
    StarPowerPhrase,
    TempoEvent,
    TimeSigEvent,
)

# Standard Rock Band / Clone Hero PART DRUMS base note for each difficulty
MIDI_DIFF_BASE: dict[str, int] = {
    "easy": 60,
    "medium": 72,
    "hard": 84,
    "expert": 96,
}

# Rock Band Pro Drums tom markers (when active, lane is TOM instead of CYMBAL)
TOM_MARKER_YELLOW = 110
TOM_MARKER_BLUE = 111
TOM_MARKER_GREEN = 112
STAR_POWER_NOTE = 116
EXPERT_PLUS_KICK = 95

_DISCO_MIX_RE = re.compile(r"^\[mix\s+([0-3])\s+drums\d+(d?)\]$", re.IGNORECASE)
_DRUM_TRACK_NAMES = {"part drums", "part drum", "drums", "drum"}


def _in_intervals(tick: int, intervals: list[tuple[int, int]]) -> bool:
    for start, end in intervals:
        if start <= tick < end or (start == end and tick == start):
            return True
    return False


def _extract_intervals(events: list[tuple[int, bool]]) -> list[tuple[int, int]]:
    """Turn sorted (tick, is_on) transitions into closed-open [start, end) intervals."""
    intervals: list[tuple[int, int]] = []
    active_start: int | None = None
    for tick, is_on in sorted(events, key=lambda x: (x[0], 0 if not x[1] else 1)):
        if is_on:
            if active_start is None:
                active_start = tick
        else:
            if active_start is not None:
                intervals.append((active_start, max(active_start + 1, tick)))
                active_start = None
    if active_start is not None:
        intervals.append((active_start, active_start + 1))
    return intervals


def _is_disco_active(tick: int, flips: list[tuple[int, bool]]) -> bool:
    state = False
    for f_tick, enabled in flips:
        if f_tick > tick:
            break
        state = enabled
    return state


def parse_midi_file(
    midi_path: Path,
    *,
    force_five_lane: bool = False,
    ini_delay_ms: int = 0,
) -> ParsedDrumChart:
    """Parse a Rock Band / Clone Hero `notes.mid` file and extract drum tracks."""
    mid = mido.MidiFile(midi_path, clip=True)
    ppq = mid.ticks_per_beat or 480

    # 1. Extract tempo & time signatures from all tracks (normally Track 0)
    tempos: list[TempoEvent] = []
    time_sigs: list[TimeSigEvent] = []
    for track in mid.tracks:
        abs_tick = 0
        for msg in track:
            abs_tick += msg.time
            if msg.type == "set_tempo":
                tempos.append(TempoEvent(tick=abs_tick, us_per_beat=int(msg.tempo)))
            elif msg.type == "time_signature":
                time_sigs.append(
                    TimeSigEvent(
                        tick=abs_tick,
                        numerator=int(msg.numerator),
                        denominator=int(msg.denominator),
                    )
                )

    if not tempos:
        tempos.append(TempoEvent(tick=0, us_per_beat=500_000))
    if not time_sigs:
        time_sigs.append(TimeSigEvent(tick=0, numerator=4, denominator=4))

    # 2. Locate PART DRUMS track
    drum_track: mido.MidiTrack | None = None
    for track in mid.tracks:
        for msg in track:
            if msg.type == "track_name":
                tname = msg.name.strip().lower()
                if tname in _DRUM_TRACK_NAMES or "drums" in tname:
                    drum_track = track
                    break
        if drum_track is not None:
            break

    if drum_track is None:
        return ParsedDrumChart(
            ticks_per_beat=ppq,
            offset_seconds=ini_delay_ms / 1000.0,
            tempos=sorted(tempos, key=lambda t: t.tick),
            time_sigs=sorted(time_sigs, key=lambda ts: ts.tick),
            difficulties={},
            star_power={},
            source_format="midi",
        )

    # 3. First pass: collect tom markers, star power, open hi-hat sysex, disco flips, and raw notes
    tom_events: dict[int, list[tuple[int, bool]]] = {
        TOM_MARKER_YELLOW: [],
        TOM_MARKER_BLUE: [],
        TOM_MARKER_GREEN: [],
    }
    sp_events: list[tuple[int, bool]] = []
    open_hh_events: dict[int, list[tuple[int, bool]]] = defaultdict(list)  # diff_idx or 0xFF
    disco_flips: dict[int, list[tuple[int, bool]]] = defaultdict(list)

    # (diff_name, lane_offset, tick, velocity)
    raw_notes: list[tuple[str, int, int, int]] = []
    has_lane_5 = False

    # Build lookup from MIDI note -> (diff_name, lane_offset 0..5)
    note_to_diff_lane: dict[int, tuple[str, int]] = {}
    for diff_name, base in MIDI_DIFF_BASE.items():
        for lane in range(6):  # 0=Kick, 1=Red, 2=Yellow, 3=Blue, 4=Green, 5=5-lane Green
            note_to_diff_lane[base + lane] = (diff_name, lane)
    note_to_diff_lane[EXPERT_PLUS_KICK] = ("expert", 0)

    abs_tick = 0
    for msg in drum_track:
        abs_tick += msg.time
        if msg.type == "text":
            m = _DISCO_MIX_RE.match(msg.text.strip())
            if m:
                d_idx = int(m.group(1))
                disco_flips[d_idx].append((abs_tick, bool(m.group(2))))
        elif msg.type == "sysex":
            # Phase Shift Sysex: 50 53 00 00 <diff> <phrase_id> <on_off>
            data = list(msg.data)
            if len(data) >= 7 and data[0:4] == [0x50, 0x53, 0x00, 0x00]:
                syx_diff = data[4]
                phrase_id = data[5]
                on_off = data[6]
                if phrase_id == 0x05:  # Open Hi-Hat
                    # Real Phase Shift sysex uses 0xFF for all difficulties; mido(clip=True) clips 0xFF -> 0x7F
                    if syx_diff in (0xFF, 0x7F):
                        open_hh_events[0xFF].append((abs_tick, on_off != 0))
                    else:
                        open_hh_events[syx_diff].append((abs_tick, on_off != 0))
        elif msg.type in ("note_on", "note_off"):
            is_on = msg.type == "note_on" and msg.velocity > 0
            note = msg.note
            if note in tom_events:
                tom_events[note].append((abs_tick, is_on))
            elif note == STAR_POWER_NOTE:
                sp_events.append((abs_tick, is_on))
            elif is_on and note in note_to_diff_lane:
                diff_name, lane = note_to_diff_lane[note]
                if lane == 5:
                    has_lane_5 = True
                raw_notes.append((diff_name, lane, abs_tick, int(msg.velocity)))

    yellow_toms = _extract_intervals(tom_events[TOM_MARKER_YELLOW])
    blue_toms = _extract_intervals(tom_events[TOM_MARKER_BLUE])
    green_toms = _extract_intervals(tom_events[TOM_MARKER_GREEN])
    has_any_tom_markers = bool(yellow_toms or blue_toms or green_toms)

    sp_intervals = _extract_intervals(sp_events)
    sp_phrases = [
        StarPowerPhrase(start_tick=s, length=max(1, e - s)) for s, e in sp_intervals
    ]

    open_hh_global = _extract_intervals(open_hh_events.get(0xFF, []))
    open_hh_by_diff = {
        idx: _extract_intervals(open_hh_events.get(idx, [])) for idx in range(4)
    }

    is_five_lane = force_five_lane or (has_lane_5 and not has_any_tom_markers)
    diff_to_idx = {"easy": 0, "medium": 1, "hard": 2, "expert": 3}

    # 4. Second pass: resolve each raw note to canonical DrumPiece
    hits_by_diff: dict[str, list[DrumHit]] = defaultdict(list)

    for diff_name, lane, tick, raw_vel in raw_notes:
        d_idx = diff_to_idx[diff_name]
        # Map Rock Band dynamic velocities (1 = ghost, 127 = accent, else 100)
        if raw_vel <= 1:
            vel = DBVR_GHOST_VELOCITY
        elif raw_vel >= 127:
            vel = DBVR_ACCENT_VELOCITY
        else:
            vel = DBVR_DEFAULT_VELOCITY

        is_open_hh = _in_intervals(tick, open_hh_global) or _in_intervals(
            tick, open_hh_by_diff[d_idx]
        )

        if lane == 0:
            hits_by_diff[diff_name].append(
                DrumHit(tick=tick, piece=DrumPiece.KICK, velocity=DBVR_DEFAULT_VELOCITY)
            )
        elif is_five_lane:
            if lane == 1:
                hits_by_diff[diff_name].append(DrumHit(tick=tick, piece=DrumPiece.SNARE, velocity=vel))
            elif lane == 2:
                piece = DrumPiece.OPEN_HAT if is_open_hh else DrumPiece.CLOSED_HAT
                hits_by_diff[diff_name].append(DrumHit(tick=tick, piece=piece, velocity=vel))
            elif lane == 3:
                hits_by_diff[diff_name].append(DrumHit(tick=tick, piece=DrumPiece.HIGH_TOM, velocity=vel))
            elif lane == 4:
                hits_by_diff[diff_name].append(DrumHit(tick=tick, piece=DrumPiece.RIGHT_CYMBAL, velocity=vel))
            elif lane == 5:
                hits_by_diff[diff_name].append(DrumHit(tick=tick, piece=DrumPiece.LOW_TOM, velocity=vel))
        else:
            # 4-lane Rock Band Pro Drums
            disco = _is_disco_active(tick, disco_flips.get(d_idx, []))
            y_is_tom = _in_intervals(tick, yellow_toms)
            b_is_tom = _in_intervals(tick, blue_toms)
            g_is_tom = _in_intervals(tick, green_toms)

            if lane == 1:
                if disco:
                    piece = DrumPiece.OPEN_HAT if is_open_hh else DrumPiece.CLOSED_HAT
                else:
                    piece = DrumPiece.SNARE
                hits_by_diff[diff_name].append(DrumHit(tick=tick, piece=piece, velocity=vel))
            elif lane == 2:
                if y_is_tom:
                    piece = DrumPiece.HIGH_TOM
                elif disco:
                    piece = DrumPiece.SNARE
                else:
                    piece = DrumPiece.OPEN_HAT if is_open_hh else DrumPiece.CLOSED_HAT
                hits_by_diff[diff_name].append(DrumHit(tick=tick, piece=piece, velocity=vel))
            elif lane == 3:
                piece = DrumPiece.MID_TOM if b_is_tom else DrumPiece.BLUE_CYMBAL_AUTO
                hits_by_diff[diff_name].append(DrumHit(tick=tick, piece=piece, velocity=vel))
            elif lane == 4:
                piece = DrumPiece.LOW_TOM if g_is_tom else DrumPiece.RIGHT_CYMBAL
                hits_by_diff[diff_name].append(DrumHit(tick=tick, piece=piece, velocity=vel))

    difficulties: dict[str, list[DrumHit]] = {}
    star_power: dict[str, list[StarPowerPhrase]] = {}
    for diff_name in ("easy", "medium", "hard", "expert"):
        if hits_by_diff.get(diff_name):
            difficulties[diff_name] = sorted(hits_by_diff[diff_name], key=lambda h: h.tick)
            star_power[diff_name] = list(sp_phrases)

    return ParsedDrumChart(
        ticks_per_beat=ppq,
        offset_seconds=ini_delay_ms / 1000.0,
        tempos=sorted(tempos, key=lambda t: t.tick),
        time_sigs=sorted(time_sigs, key=lambda ts: ts.tick),
        difficulties=difficulties,
        star_power=star_power,
        source_format="midi",
    )
