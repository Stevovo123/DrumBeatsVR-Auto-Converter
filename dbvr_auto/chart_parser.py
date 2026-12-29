"""Parser for Clone Hero / Moonscraper `.chart` files (Pro Drums & 5-Lane Drums)."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from pathlib import Path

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

DRUM_SECTION_MAP: dict[str, str] = {
    "EasyDrums": "easy",
    "MediumDrums": "medium",
    "HardDrums": "hard",
    "ExpertDrums": "expert",
}

_SECTION_RE = re.compile(r"^\[([^\]]+)\]\s*\{(.*?)^\}", re.MULTILINE | re.DOTALL)
_KV_RE = re.compile(r'^\s*([A-Za-z0-9_]+)\s*=\s*"?(.*?)"?\s*$')


def _decode_chart(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_chart_file(
    chart_path: Path,
    *,
    force_five_lane: bool = False,
    ini_delay_ms: int = 0,
) -> ParsedDrumChart:
    """Parse a `.chart` file and extract tempo map + all drum difficulties."""
    text = _decode_chart(chart_path.read_bytes())
    sections: dict[str, str] = {}
    for m in _SECTION_RE.finditer(text):
        sections[m.group(1).strip()] = m.group(2)

    # 1. [Song] metadata
    chart_meta: dict[str, str] = {}
    resolution = 192
    chart_offset = 0.0
    if "Song" in sections:
        for line in sections["Song"].splitlines():
            km = _KV_RE.match(line)
            if not km:
                continue
            k, v = km.group(1).strip(), km.group(2).strip()
            chart_meta[k] = v
            kl = k.lower()
            if kl == "resolution":
                try:
                    resolution = max(1, int(v))
                except ValueError:
                    pass
            elif kl == "offset":
                try:
                    chart_offset = float(v)
                except ValueError:
                    pass

    # Effective offset in seconds: chart Offset + song.ini delay (ms)
    offset_seconds = chart_offset + (ini_delay_ms / 1000.0)

    # 2. [SyncTrack] tempo & time signatures
    tempos: list[TempoEvent] = []
    time_sigs: list[TimeSigEvent] = []
    if "SyncTrack" in sections:
        for raw_line in sections["SyncTrack"].splitlines():
            parts = raw_line.strip().split()
            if len(parts) < 4 or parts[1] != "=":
                continue
            try:
                tick = int(parts[0])
            except ValueError:
                continue
            kind = parts[2]
            if kind == "B":
                try:
                    millibpm = int(parts[3])
                    if millibpm > 0:
                        us_per_beat = int(round(60_000_000_000 / millibpm))
                        tempos.append(TempoEvent(tick=tick, us_per_beat=us_per_beat))
                except ValueError:
                    pass
            elif kind == "TS":
                try:
                    num = int(parts[3])
                    denom_exp = int(parts[4]) if len(parts) >= 5 else 2
                    denom = int(2**denom_exp)
                    if num > 0 and denom > 0:
                        time_sigs.append(TimeSigEvent(tick=tick, numerator=num, denominator=denom))
                except ValueError:
                    pass

    if not tempos:
        tempos.append(TempoEvent(tick=0, us_per_beat=500_000))
    if not time_sigs:
        time_sigs.append(TimeSigEvent(tick=0, numerator=4, denominator=4))

    # 3. Parse drum difficulties
    difficulties: dict[str, list[DrumHit]] = {}
    star_power: dict[str, list[StarPowerPhrase]] = {}

    for sec_name, diff_name in DRUM_SECTION_MAP.items():
        if sec_name not in sections:
            continue
        notes_by_tick: dict[int, list[tuple[int, int]]] = defaultdict(list)
        sp_phrases: list[StarPowerPhrase] = []
        has_lane_5 = False

        for raw_line in sections[sec_name].splitlines():
            parts = raw_line.strip().split()
            if len(parts) < 5 or parts[1] != "=":
                continue
            try:
                tick = int(parts[0])
                kind = parts[2]
                code = int(parts[3])
                length = int(parts[4])
            except ValueError:
                continue

            if kind == "N":
                notes_by_tick[tick].append((code, length))
                if code == 5:
                    has_lane_5 = True
            elif kind == "S" and code == 2:
                sp_phrases.append(StarPowerPhrase(start_tick=tick, length=max(1, length)))

        is_five_lane = force_five_lane or has_lane_5
        hits: list[DrumHit] = []

        for tick in sorted(notes_by_tick):
            codes = notes_by_tick[tick]
            code_set = {c for c, _ in codes}
            len_by_code = {c: l for c, l in codes}

            # Pro Drums cymbal modifiers (Clone Hero .chart spec)
            y_cym = 66 in code_set
            b_cym = 67 in code_set
            g_cym = 68 in code_set

            # Accent (34..38) and Ghost (40..44) modifiers verified against EOF chart_import.c
            red_vel = (
                DBVR_GHOST_VELOCITY
                if 40 in code_set
                else (DBVR_ACCENT_VELOCITY if 34 in code_set else DBVR_DEFAULT_VELOCITY)
            )
            yel_vel = (
                DBVR_GHOST_VELOCITY
                if 41 in code_set
                else (DBVR_ACCENT_VELOCITY if 35 in code_set else DBVR_DEFAULT_VELOCITY)
            )
            blu_vel = (
                DBVR_GHOST_VELOCITY
                if 42 in code_set
                else (DBVR_ACCENT_VELOCITY if 36 in code_set else DBVR_DEFAULT_VELOCITY)
            )
            grn_vel = (
                DBVR_GHOST_VELOCITY
                if 43 in code_set
                else (DBVR_ACCENT_VELOCITY if 37 in code_set else DBVR_DEFAULT_VELOCITY)
            )

            # Kick: lane 0 or lane 32 (Expert+ double kick)
            if 0 in code_set or 32 in code_set:
                hits.append(
                    DrumHit(
                        tick=tick,
                        piece=DrumPiece.KICK,
                        velocity=DBVR_DEFAULT_VELOCITY,
                        length=len_by_code.get(0, len_by_code.get(32, 0)),
                    )
                )

            # Snare: lane 1
            if 1 in code_set:
                hits.append(
                    DrumHit(
                        tick=tick,
                        piece=DrumPiece.SNARE,
                        velocity=red_vel,
                        length=len_by_code.get(1, 0),
                    )
                )

            if is_five_lane:
                # 5-lane Guitar Hero drums: 2=Hi-Hat, 3=High Tom, 4=Crash/Right Cymbal, 5=Low/Floor Tom
                if 2 in code_set:
                    hits.append(DrumHit(tick=tick, piece=DrumPiece.CLOSED_HAT, velocity=yel_vel, length=len_by_code[2]))
                if 3 in code_set:
                    piece = DrumPiece.BLUE_CYMBAL_AUTO if b_cym else DrumPiece.HIGH_TOM
                    hits.append(DrumHit(tick=tick, piece=piece, velocity=blu_vel, length=len_by_code[3]))
                if 4 in code_set:
                    hits.append(DrumHit(tick=tick, piece=DrumPiece.RIGHT_CYMBAL, velocity=grn_vel, length=len_by_code[4]))
                if 5 in code_set:
                    hits.append(DrumHit(tick=tick, piece=DrumPiece.LOW_TOM, velocity=grn_vel, length=len_by_code[5]))
            else:
                # 4-lane Rock Band / Clone Hero Pro Drums:
                # Verified against DrumBeats VR official spec + Slipknot Duality sample:
                # Yellow = Hi-Hat (51) or High Tom (71)
                # Blue   = Ride/Left Cymbal (60/77) or Mid Tom (69)
                # Green  = Right Cymbal (79) or Low/Floor Tom (65)
                if 2 in code_set:
                    piece = DrumPiece.CLOSED_HAT if y_cym else DrumPiece.HIGH_TOM
                    hits.append(DrumHit(tick=tick, piece=piece, velocity=yel_vel, length=len_by_code[2]))
                if 3 in code_set:
                    piece = DrumPiece.BLUE_CYMBAL_AUTO if b_cym else DrumPiece.MID_TOM
                    hits.append(DrumHit(tick=tick, piece=piece, velocity=blu_vel, length=len_by_code[3]))
                if 4 in code_set:
                    piece = DrumPiece.RIGHT_CYMBAL if g_cym else DrumPiece.LOW_TOM
                    hits.append(DrumHit(tick=tick, piece=piece, velocity=grn_vel, length=len_by_code[4]))

        if hits:
            difficulties[diff_name] = hits
            star_power[diff_name] = sorted(sp_phrases, key=lambda p: p.start_tick)

    return ParsedDrumChart(
        ticks_per_beat=resolution,
        offset_seconds=offset_seconds,
        tempos=sorted(tempos, key=lambda t: t.tick),
        time_sigs=sorted(time_sigs, key=lambda ts: ts.tick),
        difficulties=difficulties,
        star_power=star_power,
        source_format="chart",
        chart_meta=chart_meta,
    )
