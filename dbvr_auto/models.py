"""Shared data models for parsed drum charts and DrumBeats VR MIDI mapping."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class DrumPiece(Enum):
    """Canonical DrumBeats VR drum/cymbal targets plus auto-resolved Blue Cymbal."""

    KICK = 36
    SNARE = 38
    CLOSED_HAT = 51
    OPEN_HAT = 55
    RIDE = 60
    RIDE_BELL = 61
    LOW_TOM = 65
    MID_TOM = 69
    HIGH_TOM = 71
    LEFT_CYMBAL = 77
    RIGHT_CYMBAL = 79
    CHINA = 81
    # Sentinel for 4-lane Pro Drums Blue Cymbal (resolved to RIDE or LEFT_CYMBAL)
    BLUE_CYMBAL_AUTO = -1


DBVR_GOLDEN_NOTE = 35
DBVR_DEFAULT_VELOCITY = 100
DBVR_GHOST_VELOCITY = 1
DBVR_ACCENT_VELOCITY = 127


@dataclass
class SongMetadata:
    title: str = "Unknown Song"
    artist: str = "Unknown Artist"
    album: str = ""
    genre: str = "Rock"
    charter: str = "Unknown"
    year: str = ""
    delay_ms: int = 0
    preview_start_ms: int | None = None
    song_length_ms: int | None = None
    five_lane_drums: bool = False
    pro_drums: bool | None = None
    diff_drums: int | None = None


@dataclass(frozen=True)
class TempoEvent:
    tick: int
    us_per_beat: int


@dataclass(frozen=True)
class TimeSigEvent:
    tick: int
    numerator: int
    denominator: int


@dataclass(frozen=True)
class DrumHit:
    tick: int
    piece: DrumPiece
    velocity: int = DBVR_DEFAULT_VELOCITY
    length: int = 0


@dataclass(frozen=True)
class StarPowerPhrase:
    start_tick: int
    length: int


@dataclass
class ParsedDrumChart:
    ticks_per_beat: int
    offset_seconds: float = 0.0
    tempos: list[TempoEvent] = field(default_factory=list)
    time_sigs: list[TimeSigEvent] = field(default_factory=list)
    difficulties: dict[str, list[DrumHit]] = field(default_factory=dict)
    star_power: dict[str, list[StarPowerPhrase]] = field(default_factory=dict)
    source_format: str = "unknown"
    chart_meta: dict[str, str] = field(default_factory=dict)
