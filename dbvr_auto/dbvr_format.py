"""Direct binary reader/writer for DrumBeats VR (.dbvr) v1 song containers.

Binary format reverse-engineered from DBVRPacker.exe (v1.0.0.0) and verified
byte-for-byte against official .dbvr packages:

Header:
  - Magic: 4 bytes = b"RVBD" (uint32 LE 1145198162 = 0x44425652)
  - Version: uint32 LE = 1
  - UTF-8 NUL-terminated metadata strings:
      1. SongID
      2. Title
      3. Artist
      4. Genre
      5. Charter
      6. Environment (internal game scene name, e.g. "RecordingStudio01")
  - 3 boolean bytes (0x00 / 0x01):
      1. HasDrumless
      2. HasDifficulties
      3. HasAlbumCover
  - Conditional Difficulty byte (ONLY present when HasDifficulties == False):
      - uint8: 0=Easy, 1=Medium, 2=Hard, 3=Expert
  - UTF-8 NUL-terminated manifest filenames (basenames only):
      1. PreviewAudioFilename (always present)
      2. AlbumCoverFilename (always present)
      3. SongFilename (always present: full mix if !HasDrumless, drumless backing if HasDrumless)
      4. DrumsFilename (ONLY if HasDrumless: isolated drums stem)
      5. MIDI filename(s):
         - If !HasDifficulties: NotesFilename (1 file)
         - If HasDifficulties: NotesEasyFilename, NotesMediumFilename,
           NotesHardFilename, NotesExpertFilename (all 4 files)
  - Alignment padding: byte 0xDB repeated until header length is a multiple of 32
    (0 bytes if already 32-byte aligned).

Body (sequential entries in the exact same order as manifest filenames):
  - UTF-8 NUL-terminated filename
  - uint32 LE payload byte length
  - raw payload bytes
"""

from __future__ import annotations

import hashlib
import io
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

DBVR_MAGIC = b"RVBD"
DBVR_MAGIC_INT = 1145198162  # 0x44425652
DBVR_VERSION = 1
DBVR_PAD_BYTE = 0xDB
DBVR_ALIGNMENT = 32

DIFFICULTY_ORDER = ("easy", "medium", "hard", "expert")
DIFFICULTY_TO_INDEX: dict[str, int] = {name: idx for idx, name in enumerate(DIFFICULTY_ORDER)}
INDEX_TO_DIFFICULTY: dict[int, str] = {idx: name for idx, name in enumerate(DIFFICULTY_ORDER)}

# Matches DBVRPacker.Form1.EnvToGameEnv exactly
ENV_TO_GAME_ENV: dict[str, str] = {
    "Studio": "RecordingStudio01",
    "Stage": "RecordingStudio01",
    "Hell": "Hell",
    "Ocean": "Ocean",
    "Arctic": "LVL_Arctic_artonly",
    "Moon": "Moon",
    "Synthwave": "Synthwave01",
    "Haunted Asylum": "HauntedAsylum",
    "Highschool": "Highschool",
}

# Unique friendly stage names (excludes the "Stage" alias for "Studio")
UNIQUE_STAGE_NAMES: tuple[str, ...] = (
    "Arctic",
    "Haunted Asylum",
    "Hell",
    "Highschool",
    "Moon",
    "Ocean",
    "Studio",
    "Synthwave",
)
STAGE_RANDOM = "Random"

VALID_GAME_ENVS: set[str] = set(ENV_TO_GAME_ENV.values())


def is_random_environment(env: str | None) -> bool:
    """Return True when the stage setting requests random per-song stage assignment."""
    return bool(env and env.strip().lower() == STAGE_RANDOM.lower())

_ENV_LOOKUP_LOWER: dict[str, str] = {
    **{k.lower(): v for k, v in ENV_TO_GAME_ENV.items()},
    **{v.lower(): v for v in VALID_GAME_ENVS},
    "recordingstudio": "RecordingStudio01",
    "hauntedasylum": "HauntedAsylum",
    "synthwave01": "Synthwave01",
    "studio": "RecordingStudio01",
}


def resolve_game_environment(env: str | None) -> str:
    """Resolve a friendly or internal DrumBeats VR environment name."""
    if not env:
        return "RecordingStudio01"
    cleaned = env.strip()
    if cleaned in ENV_TO_GAME_ENV:
        return ENV_TO_GAME_ENV[cleaned]
    if cleaned in VALID_GAME_ENVS:
        return cleaned
    return _ENV_LOOKUP_LOWER.get(cleaned.lower(), "RecordingStudio01")


def generate_song_id(
    artist: str,
    title: str,
    charter: str = "",
    prefix: str = "AUTO",
) -> str:
    """Generate a deterministic leaderboard SongID like 'AUTO12345'."""
    clean_prefix = re.sub(r"[^A-Za-z0-9]", "", (prefix or "AUTO")).upper()[:6] or "AUTO"
    key = f"{artist.strip().lower()}|{title.strip().lower()}|{charter.strip().lower()}"
    digest = hashlib.sha1(key.encode("utf-8")).digest()
    num = int.from_bytes(digest[:4], "big") % 100000
    return f"{clean_prefix}{num:05d}"


def sanitize_filename(name: str, fallback: str = "Unknown", max_len: int = 80) -> str:
    """Sanitize a string for safe Windows / FAT32 / exFAT filenames."""
    # Strip HTML-style Clone Hero color tags if any leaked into metadata
    cleaned = re.sub(r"<[^>]+>", "", name or "")
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ._-")
    if not cleaned:
        return fallback
    return cleaned[:max_len].strip(" .")


def default_dbvr_filename(song_id: str, artist: str, title: str) -> str:
    """Build the DBVRPacker default filename pattern: '{SongID}_{Artist}-{Title}.dbvr'."""
    safe_id = sanitize_filename(song_id, fallback="AUTO00000", max_len=24)
    safe_artist = sanitize_filename(artist, fallback="Unknown Artist", max_len=50)
    safe_title = sanitize_filename(title, fallback="Unknown Song", max_len=60)
    return f"{safe_id}_{safe_artist}-{safe_title}.dbvr"


@dataclass
class DBVRMetadata:
    song_id: str
    title: str
    artist: str
    genre: str = "Rock"
    charter: str = "Unknown"
    environment: str = "RecordingStudio01"
    has_drumless: bool = False
    has_difficulties: bool = False
    has_album_cover: bool = True
    difficulty: int = 3  # 0=Easy, 1=Medium, 2=Hard, 3=Expert (used when !has_difficulties)
    preview_filename: str = "preview.ogg"
    album_cover_filename: str = "cover.png"
    song_filename: str = "song.ogg"
    drums_filename: str = ""
    notes_filename: str = ""
    notes_easy_filename: str = ""
    notes_medium_filename: str = ""
    notes_hard_filename: str = ""
    notes_expert_filename: str = ""

    def manifest_filenames(self) -> list[str]:
        """Return ordered embedded filenames exactly matching DBVRPacker layout."""
        names = [
            self.preview_filename,
            self.album_cover_filename,
            self.song_filename,
        ]
        if self.has_drumless:
            names.append(self.drums_filename)
        if not self.has_difficulties:
            names.append(self.notes_filename)
        else:
            names.extend(
                [
                    self.notes_easy_filename,
                    self.notes_medium_filename,
                    self.notes_hard_filename,
                    self.notes_expert_filename,
                ]
            )
        return names


def _write_cstr(buf: io.BytesIO, value: str | None) -> int:
    encoded = (value or "").encode("utf-8")
    buf.write(encoded)
    buf.write(b"\x00")
    return len(encoded) + 1


def _read_cstr(buf: io.BytesIO) -> str:
    out = bytearray()
    while True:
        ch = buf.read(1)
        if not ch:
            raise ValueError("Unexpected EOF while reading null-terminated string in .dbvr")
        if ch == b"\x00":
            return out.decode("utf-8")
        out.extend(ch)


@dataclass
class DBVRPackage:
    """In-memory representation of a complete .dbvr package."""

    metadata: DBVRMetadata
    entries: list[tuple[str, bytes]] = field(default_factory=list)

    def entry_map(self) -> dict[str, bytes]:
        return {name: data for name, data in self.entries}

    def validate(self) -> None:
        """Validate all required fields match DBVRPacker.ValidateFields expectations."""
        m = self.metadata
        if not m.song_id:
            raise ValueError("DBVRMetadata.song_id must be non-empty")
        if not m.title:
            raise ValueError("DBVRMetadata.title must be non-empty")
        if not m.artist:
            raise ValueError("DBVRMetadata.artist must be non-empty")
        if not m.charter:
            raise ValueError("DBVRMetadata.charter must be non-empty")
        if not (0 <= m.difficulty <= 3):
            raise ValueError(f"DBVRMetadata.difficulty must be 0..3, got {m.difficulty}")

        expected_names = m.manifest_filenames()
        for name in expected_names:
            if not name:
                raise ValueError(f"Empty manifest filename in {expected_names}")

        if len(self.entries) != len(expected_names):
            raise ValueError(
                f"Expected {len(expected_names)} payload entries ({expected_names}), "
                f"got {len(self.entries)}"
            )
        for (entry_name, payload), expected in zip(self.entries, expected_names):
            if entry_name != expected:
                raise ValueError(
                    f"Payload entry name mismatch: expected {expected!r}, got {entry_name!r}"
                )
            if not payload:
                raise ValueError(f"Payload for {entry_name!r} is empty")

    def to_bytes(self) -> bytes:
        """Serialize package into exact DBVR v1 binary format."""
        self.validate()
        m = self.metadata
        buf = io.BytesIO()

        # Magic + Version
        buf.write(struct.pack("<II", DBVR_MAGIC_INT, DBVR_VERSION))

        # Metadata C-strings
        _write_cstr(buf, m.song_id)
        _write_cstr(buf, m.title)
        _write_cstr(buf, m.artist)
        _write_cstr(buf, m.genre)
        _write_cstr(buf, m.charter)
        _write_cstr(buf, resolve_game_environment(m.environment))

        # Boolean flags
        buf.write(
            struct.pack(
                "<BBB",
                1 if m.has_drumless else 0,
                1 if m.has_difficulties else 0,
                1 if m.has_album_cover else 0,
            )
        )

        # Conditional single-difficulty byte
        if not m.has_difficulties:
            buf.write(struct.pack("<B", m.difficulty))

        # Manifest filenames
        for fname in m.manifest_filenames():
            _write_cstr(buf, fname)

        # Pad header to 32-byte boundary using 0xDB (matching Form1.PadTo32)
        rem = buf.tell() % DBVR_ALIGNMENT
        if rem != 0:
            buf.write(bytes([DBVR_PAD_BYTE]) * (DBVR_ALIGNMENT - rem))

        # File payloads
        for fname, payload in self.entries:
            _write_cstr(buf, fname)
            buf.write(struct.pack("<I", len(payload)))
            buf.write(payload)

        return buf.getvalue()

    def write(self, output_path: Path | str) -> Path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(self.to_bytes())
        return out

    @classmethod
    def from_bytes(cls, data: bytes) -> "DBVRPackage":
        """Parse a .dbvr v1 binary buffer, matching DBVRPacker.Form1.LoadPackFile."""
        buf = io.BytesIO(data)
        header_head = buf.read(8)
        if len(header_head) < 8:
            raise ValueError("File too small to be a valid .dbvr package")
        magic_int, version = struct.unpack("<II", header_head)
        if magic_int != DBVR_MAGIC_INT:
            raise ValueError(f"Invalid DBVR magic: {header_head[:4]!r}")
        if version != DBVR_VERSION:
            raise ValueError(f"Unsupported DBVR version: {version}")

        song_id = _read_cstr(buf)
        title = _read_cstr(buf)
        artist = _read_cstr(buf)
        genre = _read_cstr(buf)
        charter = _read_cstr(buf)
        environment = _read_cstr(buf)

        flags = buf.read(3)
        if len(flags) < 3:
            raise ValueError("Truncated DBVR flags")
        has_drumless = bool(flags[0])
        has_difficulties = bool(flags[1])
        has_album_cover = bool(flags[2])

        difficulty = 0
        if not has_difficulties:
            diff_b = buf.read(1)
            if not diff_b:
                raise ValueError("Truncated DBVR difficulty byte")
            difficulty = diff_b[0]

        preview_filename = _read_cstr(buf)
        album_cover_filename = _read_cstr(buf)
        song_filename = _read_cstr(buf)
        drums_filename = _read_cstr(buf) if has_drumless else ""

        notes_filename = ""
        notes_easy = notes_med = notes_hard = notes_exp = ""
        if not has_difficulties:
            notes_filename = _read_cstr(buf)
        else:
            notes_easy = _read_cstr(buf)
            notes_med = _read_cstr(buf)
            notes_hard = _read_cstr(buf)
            notes_exp = _read_cstr(buf)

        # Align reader to 32-byte boundary (matching Form1.AlignReaderTo32)
        rem = buf.tell() % DBVR_ALIGNMENT
        if rem != 0:
            buf.seek(DBVR_ALIGNMENT - rem, io.SEEK_CUR)

        meta = DBVRMetadata(
            song_id=song_id,
            title=title,
            artist=artist,
            genre=genre,
            charter=charter,
            environment=environment,
            has_drumless=has_drumless,
            has_difficulties=has_difficulties,
            has_album_cover=has_album_cover,
            difficulty=difficulty,
            preview_filename=preview_filename,
            album_cover_filename=album_cover_filename,
            song_filename=song_filename,
            drums_filename=drums_filename,
            notes_filename=notes_filename,
            notes_easy_filename=notes_easy,
            notes_medium_filename=notes_med,
            notes_hard_filename=notes_hard,
            notes_expert_filename=notes_exp,
        )

        entries: list[tuple[str, bytes]] = []
        expected_count = len(meta.manifest_filenames())
        for _ in range(expected_count):
            name = _read_cstr(buf)
            len_bytes = buf.read(4)
            if len(len_bytes) < 4:
                raise ValueError(f"Truncated payload length for entry {name!r}")
            (length,) = struct.unpack("<I", len_bytes)
            payload = buf.read(length)
            if len(payload) != length:
                raise ValueError(
                    f"Truncated payload for {name!r}: expected {length}, got {len(payload)}"
                )
            entries.append((name, payload))

        if buf.tell() != len(data):
            raise ValueError(
                f"Trailing bytes after .dbvr payloads: read {buf.tell()} of {len(data)} bytes"
            )

        return cls(metadata=meta, entries=entries)

    @classmethod
    def read(cls, input_path: Path | str) -> "DBVRPackage":
        return cls.from_bytes(Path(input_path).read_bytes())


def build_dbvr_package(
    *,
    song_id: str,
    title: str,
    artist: str,
    genre: str,
    charter: str,
    environment: str,
    preview_audio: tuple[str, bytes],
    album_cover: tuple[str, bytes],
    song_audio: tuple[str, bytes],
    drums_audio: tuple[str, bytes] | None,
    difficulty_midis: Mapping[str, tuple[str, bytes]],
) -> tuple[DBVRPackage, list[str], dict[str, str]]:
    """Construct a DBVRPackage from assets and available difficulty MIDIs.

    Returns:
      (package, native_difficulties, cloned_slots)

    Because .dbvr v1 supports either 1 difficulty (HasDifficulties=False) or
    all 4 difficulties (HasDifficulties=True), when 2 or 3 native difficulties
    are present, missing slots are filled from the nearest available difficulty
    and reported in `cloned_slots` (e.g. {'easy': 'hard', 'medium': 'hard'}).
    """
    available = [d for d in DIFFICULTY_ORDER if d in difficulty_midis]
    if not available:
        raise ValueError("At least one drum difficulty MIDI is required")

    preview_name, preview_bytes = Path(preview_audio[0]).name, preview_audio[1]
    cover_name, cover_bytes = Path(album_cover[0]).name, album_cover[1]
    song_name, song_bytes = Path(song_audio[0]).name, song_audio[1]

    has_drumless = drums_audio is not None
    drums_name = Path(drums_audio[0]).name if drums_audio else ""

    cloned_slots: dict[str, str] = {}
    entries: list[tuple[str, bytes]] = [
        (preview_name, preview_bytes),
        (cover_name, cover_bytes),
        (song_name, song_bytes),
    ]
    if drums_audio is not None:
        entries.append((drums_name, drums_audio[1]))

    if len(available) == 1:
        diff_name = available[0]
        midi_name, midi_bytes = difficulty_midis[diff_name]
        midi_base = Path(midi_name).name
        entries.append((midi_base, midi_bytes))
        meta = DBVRMetadata(
            song_id=song_id,
            title=title,
            artist=artist,
            genre=genre or "Rock",
            charter=charter or "Unknown",
            environment=resolve_game_environment(environment),
            has_drumless=has_drumless,
            has_difficulties=False,
            has_album_cover=True,
            difficulty=DIFFICULTY_TO_INDEX[diff_name],
            preview_filename=preview_name,
            album_cover_filename=cover_name,
            song_filename=song_name,
            drums_filename=drums_name,
            notes_filename=midi_base,
        )
    else:
        # Must populate all 4 difficulty slots in order: easy, medium, hard, expert.
        resolved: dict[str, tuple[str, bytes]] = {}
        for idx, slot in enumerate(DIFFICULTY_ORDER):
            if slot in difficulty_midis:
                fname, payload = difficulty_midis[slot]
                resolved[slot] = (Path(fname).name, payload)
            else:
                # Pick nearest available difficulty (prefer easier on tie? prefer closest index,
                # breaking ties toward harder so notes aren't overly simplified).
                nearest = min(
                    available,
                    key=lambda cand: (abs(DIFFICULTY_TO_INDEX[cand] - idx), -DIFFICULTY_TO_INDEX[cand]),
                )
                _, payload = difficulty_midis[nearest]
                resolved[slot] = (f"notes_{slot}.mid", payload)
                cloned_slots[slot] = nearest

        for slot in DIFFICULTY_ORDER:
            entries.append(resolved[slot])

        meta = DBVRMetadata(
            song_id=song_id,
            title=title,
            artist=artist,
            genre=genre or "Rock",
            charter=charter or "Unknown",
            environment=resolve_game_environment(environment),
            has_drumless=has_drumless,
            has_difficulties=True,
            has_album_cover=True,
            difficulty=3,
            preview_filename=preview_name,
            album_cover_filename=cover_name,
            song_filename=song_name,
            drums_filename=drums_name,
            notes_easy_filename=resolved["easy"][0],
            notes_medium_filename=resolved["medium"][0],
            notes_hard_filename=resolved["hard"][0],
            notes_expert_filename=resolved["expert"][0],
        )

    pkg = DBVRPackage(metadata=meta, entries=entries)
    pkg.validate()
    return pkg, available, cloned_slots
