"""DrumBeats VR MIDI exporter (Type 1, 2 tracks, 480 PPQ, per-difficulty .mid).

Verified against:
  - DrumBeats VR official charting guide (mod.io/g/drumbeats-vr/r/creating-charts-for-drumbeats-vr-simple)
  - Sample official package TEST00029_Slipknot-Duality.dbvr
  - raynebc/editor-on-fire src/drumbeats.c (with inverted High/Low tom bug corrected)

MIDI note map:
  35  Golden Notes (Star Power phrase duration)
  36  Kick
  38  Snare (velocity 100 normal, 1 ghost, 127 accent)
  51  Closed Hi-Hat
  55  Open Hi-Hat
  60  Ride
  61  Ride Bell
  65  Low Tom (Floor Tom)
  69  Mid Tom
  71  High Tom
  77  Left Cymbal (Left Crash)
  79  Right Cymbal (Right Crash)
  81  China
"""

from __future__ import annotations

import io
import math
from collections import defaultdict

import mido

from dbvr_auto.models import (
    DBVR_DEFAULT_VELOCITY,
    DBVR_GOLDEN_NOTE,
    DrumHit,
    DrumPiece,
    ParsedDrumChart,
    StarPowerPhrase,
    TempoEvent,
    TimeSigEvent,
)

DBVR_PPQ = 480
DEFAULT_HIT_TICKS = 60  # 1/8 beat at 480 PPQ (matches Slipknot sample MIDI)
MAX_MIDI_TEMPO_US = 15_000_000  # Safe below 24-bit MIDI tempo max (16,777,215 us)
# Blue cymbal spacing threshold (in ticks at 480 PPQ): <= 2.25 beats -> Ride, else Left Cymbal
AUTO_RIDE_MAX_GAP_TICKS = int(DBVR_PPQ * 2.25)


def _scale_tick(tick: int, src_ppq: int, dst_ppq: int = DBVR_PPQ) -> int:
    if src_ppq == dst_ppq:
        return tick
    return int(round(tick * dst_ppq / src_ppq))


def resolve_chart_blue_cymbals(
    chart: ParsedDrumChart,
    mode: str = "auto",
) -> ParsedDrumChart:
    """Resolve `BLUE_CYMBAL_AUTO` on a ParsedDrumChart BEFORE difficulty reduction.

    Using the highest available native difficulty ensures:
      1. Isolated Left Crash accents receive Crash priority during reduction.
      2. Steady Ride grooves remain Ride (60) consistently on Easy/Medium/Hard
         instead of flipping into Left Crash (77) when thinned.
    """
    mode = (mode or "auto").lower()
    if mode not in ("auto", "ride", "left"):
        raise ValueError(f"Unsupported blue_cymbal_mode: {mode!r}")

    src_ppq = chart.ticks_per_beat or 480
    max_gap_src = int(round(src_ppq * 2.25))

    # Build a canonical tick->piece classification from the highest populated difficulty
    # (unioning any additional blue cymbal ticks from other native difficulties).
    all_blue_ticks = sorted(
        {
            h.tick
            for hits in chart.difficulties.values()
            for h in hits
            if h.piece == DrumPiece.BLUE_CYMBAL_AUTO
        }
    )
    if not all_blue_ticks:
        return chart

    blue_piece_by_tick: dict[int, DrumPiece] = {}
    if mode == "ride":
        for t in all_blue_ticks:
            blue_piece_by_tick[t] = DrumPiece.RIDE
    elif mode == "left":
        for t in all_blue_ticks:
            blue_piece_by_tick[t] = DrumPiece.LEFT_CYMBAL
    else:
        for i, t in enumerate(all_blue_ticks):
            prev_close = i > 0 and (t - all_blue_ticks[i - 1]) <= max_gap_src
            next_close = i + 1 < len(all_blue_ticks) and (all_blue_ticks[i + 1] - t) <= max_gap_src
            blue_piece_by_tick[t] = (
                DrumPiece.RIDE if (prev_close or next_close) else DrumPiece.LEFT_CYMBAL
            )

    new_diffs: dict[str, list[DrumHit]] = {}
    for diff, hits in chart.difficulties.items():
        new_diffs[diff] = [
            DrumHit(
                tick=h.tick,
                piece=blue_piece_by_tick[h.tick] if h.piece == DrumPiece.BLUE_CYMBAL_AUTO else h.piece,
                velocity=h.velocity,
                length=h.length,
            )
            for h in hits
        ]

    return ParsedDrumChart(
        ticks_per_beat=chart.ticks_per_beat,
        offset_seconds=chart.offset_seconds,
        tempos=list(chart.tempos),
        time_sigs=list(chart.time_sigs),
        difficulties=new_diffs,
        star_power={k: list(v) for k, v in chart.star_power.items()},
        source_format=chart.source_format,
        chart_meta=dict(chart.chart_meta),
    )


def _resolve_blue_cymbals(
    scaled_hits: list[tuple[int, DrumPiece, int]],
    mode: str = "auto",
) -> list[tuple[int, int, int]]:
    """Resolve DrumPiece (including BLUE_CYMBAL_AUTO) into final DBVR MIDI note numbers."""
    mode = (mode or "auto").lower()
    if mode not in ("auto", "ride", "left"):
        raise ValueError(f"Unsupported blue_cymbal_mode: {mode!r}")

    blue_ticks = sorted(
        {tick for tick, piece, _ in scaled_hits if piece == DrumPiece.BLUE_CYMBAL_AUTO}
    )

    # Decide per-tick whether BLUE_CYMBAL_AUTO is Ride (60) or Left Cymbal (77)
    blue_map: dict[int, int] = {}
    if mode == "ride":
        for t in blue_ticks:
            blue_map[t] = DrumPiece.RIDE.value
    elif mode == "left":
        for t in blue_ticks:
            blue_map[t] = DrumPiece.LEFT_CYMBAL.value
    else:
        for i, t in enumerate(blue_ticks):
            prev_close = i > 0 and (t - blue_ticks[i - 1]) <= AUTO_RIDE_MAX_GAP_TICKS
            next_close = i + 1 < len(blue_ticks) and (blue_ticks[i + 1] - t) <= AUTO_RIDE_MAX_GAP_TICKS
            blue_map[t] = DrumPiece.RIDE.value if (prev_close or next_close) else DrumPiece.LEFT_CYMBAL.value

    resolved: list[tuple[int, int, int]] = []
    for tick, piece, vel in scaled_hits:
        note_num = blue_map[tick] if piece == DrumPiece.BLUE_CYMBAL_AUTO else piece.value
        resolved.append((tick, note_num, vel))
    return resolved


def _build_lead_in(offset_seconds: float) -> tuple[int, list[TempoEvent], list[TimeSigEvent]]:
    """Build exact lead-in beat(s) at tick 0 when chart starts after audio 0.0s."""
    if offset_seconds <= 0.0005:
        return 0, [], []

    total_us = int(round(offset_seconds * 1_000_000))
    num_beats = max(1, math.ceil(total_us / MAX_MIDI_TEMPO_US))
    base_us = total_us // num_beats
    rem_us = total_us - (base_us * num_beats)

    lead_tempos: list[TempoEvent] = []
    for b in range(num_beats):
        us = base_us + (1 if b < rem_us else 0)
        lead_tempos.append(TempoEvent(tick=b * DBVR_PPQ, us_per_beat=us))

    lead_ts = [TimeSigEvent(tick=0, numerator=1, denominator=4)]
    return num_beats * DBVR_PPQ, lead_tempos, lead_ts


def _dedupe_by_tick(events: list[tuple[int, object]]) -> list[tuple[int, object]]:
    """Keep the last event when multiple identical-type meta events share the same tick."""
    by_tick: dict[int, object] = {}
    for tick, val in events:
        by_tick[tick] = val
    return sorted(by_tick.items(), key=lambda kv: kv[0])


def export_difficulty_midi_bytes(
    chart: ParsedDrumChart,
    difficulty: str,
    *,
    track_title: str = "DrumBeats VR",
    blue_cymbal_mode: str = "auto",
) -> bytes:
    """Export one difficulty of a ParsedDrumChart as DrumBeats VR `.mid` bytes."""
    if difficulty not in chart.difficulties or not chart.difficulties[difficulty]:
        raise ValueError(f"Difficulty {difficulty!r} has no drum notes")

    src_ppq = chart.ticks_per_beat or 480
    # Positive offset -> prepend lead-in beats (matching EOF's eof_replace_chart_delay_with_beat).
    # Negative offset is handled by trimming the audio front so chart tick 0 stays >= 0.
    lead_ticks, lead_tempos, lead_ts = _build_lead_in(chart.offset_seconds)

    # --- Track 0: Tempo & Time Signature track ---
    scaled_tempos = [
        TempoEvent(tick=_scale_tick(t.tick, src_ppq) + lead_ticks, us_per_beat=t.us_per_beat)
        for t in chart.tempos
    ]
    scaled_ts = [
        TimeSigEvent(
            tick=_scale_tick(ts.tick, src_ppq) + lead_ticks,
            numerator=ts.numerator,
            denominator=ts.denominator,
        )
        for ts in chart.time_sigs
    ]

    all_tempos = lead_tempos + scaled_tempos
    all_ts = lead_ts + scaled_ts

    # Ensure tick 0 has tempo & time signature
    tempo_map = {t.tick: t.us_per_beat for t in all_tempos}
    if 0 not in tempo_map:
        tempo_map[0] = 500_000
    ts_map = {ts.tick: (ts.numerator, ts.denominator) for ts in all_ts}
    if 0 not in ts_map:
        ts_map[0] = (4, 4)

    meta_events: list[tuple[int, int, mido.MetaMessage]] = []
    meta_events.append((0, 0, mido.MetaMessage("track_name", name=track_title, time=0)))
    for tick, (num, denom) in sorted(ts_map.items()):
        # Clamp denominator to valid power of 2 for MIDI spec
        safe_denom = denom if denom in (1, 2, 4, 8, 16, 32) else 4
        meta_events.append(
            (tick, 1, mido.MetaMessage("time_signature", numerator=num, denominator=safe_denom, time=0))
        )
    for tick, us in sorted(tempo_map.items()):
        clamped_us = max(1, min(16_777_215, int(us)))
        meta_events.append((tick, 2, mido.MetaMessage("set_tempo", tempo=clamped_us, time=0)))

    meta_events.sort(key=lambda e: (e[0], e[1]))

    tempo_track = mido.MidiTrack()
    last_tick = 0
    for tick, _, msg in meta_events:
        msg.time = max(0, tick - last_tick)
        tempo_track.append(msg)
        last_tick = tick
    tempo_track.append(mido.MetaMessage("end_of_track", time=0))

    # --- Track 1: Single Drum Notes track (Channel 0) ---
    raw_hits: list[DrumHit] = chart.difficulties[difficulty]
    scaled_hits = [
        (_scale_tick(h.tick, src_ppq) + lead_ticks, h.piece, h.velocity)
        for h in raw_hits
    ]
    resolved = _resolve_blue_cymbals(scaled_hits, mode=blue_cymbal_mode)

    # Deduplicate same (tick, note) preserving strongest non-ghost or ghost velocity cleanly
    by_note: dict[int, dict[int, int]] = defaultdict(dict)
    for tick, note_num, vel in resolved:
        if tick in by_note[note_num]:
            by_note[note_num][tick] = max(by_note[note_num][tick], vel)
        else:
            by_note[note_num][tick] = vel

    # Build non-overlapping (tick, priority, mido.Message) list; priority 0 = note_off, 1 = note_on
    note_events: list[tuple[int, int, mido.Message]] = []

    for note_num, tick_vels in by_note.items():
        sorted_ticks = sorted(tick_vels.keys())
        for idx, start in enumerate(sorted_ticks):
            vel = max(1, min(127, tick_vels[start]))
            end = start + DEFAULT_HIT_TICKS
            if idx + 1 < len(sorted_ticks):
                next_start = sorted_ticks[idx + 1]
                end = min(end, max(start + 1, next_start - 1))
            note_events.append(
                (start, 1, mido.Message("note_on", channel=0, note=note_num, velocity=vel, time=0))
            )
            note_events.append(
                (end, 0, mido.Message("note_off", channel=0, note=note_num, velocity=0, time=0))
            )

    # Add Star Power / Golden Notes (MIDI note 35) preserving phrase duration
    sp_list: list[StarPowerPhrase] = chart.star_power.get(difficulty, [])
    scaled_sp = sorted(
        (
            _scale_tick(p.start_tick, src_ppq) + lead_ticks,
            max(1, _scale_tick(p.start_tick + p.length, src_ppq) - _scale_tick(p.start_tick, src_ppq)),
        )
        for p in sp_list
    )
    # Merge or clamp overlapping star power intervals
    for idx, (start, length) in enumerate(scaled_sp):
        end = start + max(1, length)
        if idx + 1 < len(scaled_sp):
            next_start = scaled_sp[idx + 1][0]
            if next_start <= start:
                continue
            end = min(end, max(start + 1, next_start - 1))
        note_events.append(
            (
                start,
                1,
                mido.Message(
                    "note_on",
                    channel=0,
                    note=DBVR_GOLDEN_NOTE,
                    velocity=DBVR_DEFAULT_VELOCITY,
                    time=0,
                ),
            )
        )
        note_events.append(
            (end, 0, mido.Message("note_off", channel=0, note=DBVR_GOLDEN_NOTE, velocity=0, time=0))
        )

    note_events.sort(key=lambda e: (e[0], e[1], e[2].note))

    notes_track = mido.MidiTrack()
    notes_track.append(mido.MetaMessage("track_name", name="PART DRUMS", time=0))
    last_tick = 0
    for tick, _, msg in note_events:
        msg.time = max(0, tick - last_tick)
        notes_track.append(msg)
        last_tick = tick
    notes_track.append(mido.MetaMessage("end_of_track", time=0))

    out_mid = mido.MidiFile(type=1, ticks_per_beat=DBVR_PPQ)
    out_mid.tracks.append(tempo_track)
    out_mid.tracks.append(notes_track)

    bio = io.BytesIO()
    out_mid.save(file=bio)
    return bio.getvalue()
